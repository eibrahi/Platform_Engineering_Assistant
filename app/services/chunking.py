"""
Zerlegt Texte in Stücke für Embeddings.

Reine Funktionen: keine Datenbank, kein Netz. Ablauf für jede Art:
1. Text an den Grenzen der Art in Abschnitte teilen
   ('text': ein Abschnitt, 'markdown': Überschriften, 'terraform': Blöcke der obersten Ebene,
   'yaml': Schlüssel der obersten Ebene). Welche Art eine Datei ist, sagt kind_for_path().
2. Zu große Abschnitte an Leerzeilen teilen, notfalls an Zeilen, im Extremfall mitten im Text.
3. Benachbarte Teile zusammenfassen, solange das Stück höchstens MAX_TOKENS hat.
   Ausnahme Markdown: nie über eine Überschrift hinweg (ein Stück beginnt an einer Überschrift).
4. Leere Stücke weglassen.
"""
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import PurePosixPath
from typing import Any

import tiktoken

# Version der Zerlegungsregeln. ERHÖHEN, wenn sich an den Regeln in dieser Datei etwas
# ändert, das andere Stücke oder andere meta-Angaben ergibt. Die Version geht in den
# Hash jedes Dokuments ein (documents.content_hash()); danach gilt beim nächsten Einlesen
# jede Datei als geändert und wird neu zerlegt und eingebettet.
#   1: Regeln aus 4a (add-document-store)
#   2: Überschriften in meta['headings'] bereinigt (clean_heading)
CHUNKER_VERSION = 2

# Obergrenze pro Stück; nach 4b (Suche) ggf. anpassen
MAX_TOKENS = 800
# Dieselbe Kodierung wie text-embedding-3-small
ENCODING_NAME = 'cl100k_base'
# Damit werden Teile beim Zusammenfassen verbunden
PARAGRAPH_SEPARATOR = '\n\n'
# Überschriften der Ebenen 1 bis 3, die einen neuen Abschnitt beginnen; '####' zählt nicht
MARKDOWN_HEADING = re.compile(r'(#{1,3})\s+(.*\S)')
# Markdown-Abschnitte darunter wandern vor ihr erstes Unterkapitel (z. B. terraform-docs:
# '## Required Inputs / The following input variables are required:' mit 11 Token)
MIN_SECTION_TOKENS = 30
# Beginn oder Ende eines Code-Blocks; darin ist '# Kommentar' keine Überschrift
MARKDOWN_FENCE = ('```', '~~~')
# Zum Bereinigen von Überschriften (nur für meta['headings'], der Text bleibt, wie er ist):
# HTML-Tag wie '<a name="input_location">' oder '</a>'
HTML_TAG = re.compile(r'<[^>]+>')
# Markdown-Link '[Text](Ziel)' oder Bild '![Text](Ziel)'; übrig bleibt der Text
MARKDOWN_LINK = re.compile(r'!?\[([^\]]*)\]\([^)]*\)')
# Backslash-Escape wie '\_' in 'input\_location'; übrig bleibt das Zeichen
MARKDOWN_ESCAPE = re.compile(r'\\([\\`*_{}\[\]()#+\-.!|<>~])')
# Zeile in Spalte 0, die einen Terraform-Block der obersten Ebene beginnt; '{' steht nach
# terraform fmt immer in derselben Zeile (auch bei Einzeilern wie 'data "x" "y" {}')
TERRAFORM_BLOCK = re.compile(
    r'(resource|data|module|variable|output|locals|provider|terraform)\b([^{]*)\{'
)
# Schlüssel der obersten Ebene in YAML: Zeile in Spalte 0 wie 'resources:' oder 'bundle: x'
# (eingerückte Zeilen, Listen '- ...', Kommentare und '---' passen nicht)
YAML_KEY = re.compile(r'([\w"\'][^:#]*?)\s*:(\s|$)')
# Kommentarzeilen direkt über einem Block oder Schlüssel gehören zu diesem
COMMENT_PREFIXES = ('#', '//')
# Dateiendung -> Art; alles andere ist 'text'
KIND_BY_SUFFIX = {
    '.md': 'markdown',
    '.markdown': 'markdown',   # z. B. Doku des azurerm-Providers: *.html.markdown
    '.tf': 'terraform',
    '.tfvars': 'terraform',
    '.yml': 'yaml',
    '.yaml': 'yaml',
}
# meta-Angabe eines Abschnitts -> Liste aller dieser Angaben in einem Stück
COMBINED_META_KEYS = {'block': 'blocks', 'key': 'keys'}


@dataclass
class Chunk:
    """Ein fertiges Stück: Text, Länge in Token und Zusatzangaben (z. B. Überschriften)."""
    content: str
    token_count: int
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Section:
    """Ein Abschnitt vor dem Zusammenfassen; seine meta erbt das Stück, das mit ihm beginnt."""
    text: str
    meta: dict[str, Any] = field(default_factory=dict)


@cache
def _encoding() -> tiktoken.Encoding:
    # Laden kostet Zeit, darum nur einmal (cache merkt sich das Ergebnis)
    return tiktoken.get_encoding(ENCODING_NAME)


def count_tokens(text: str) -> int:
    """Anzahl der Token, so wie das Embedding-Modell sie zählt."""
    return len(_encoding().encode(text))


def chunk_text(text: str, kind: str = 'text') -> list[Chunk]:
    """Zerlegt einen Text der Art `kind` in Stücke mit höchstens MAX_TOKENS Token."""
    splitter = _SECTION_SPLITTERS.get(kind)
    if splitter is None:
        raise ValueError(f'Unbekannte Art: {kind!r}')
    # Windows-Zeilenenden vereinheitlichen, sonst greifen die Trenner '\n' nicht
    text = text.replace('\r\n', '\n')
    sections = splitter(text)
    if kind in _KEEP_SECTIONS_APART:
        # Jeder Abschnitt für sich: zu große werden geteilt, kleine aber nie zusammengelegt
        return [chunk for section in sections for chunk in _pack([section])]
    return _pack(sections)


def clean_heading(title: str) -> str:
    """Bereinigt eine Markdown-Überschrift für Quellenangaben.

    '<a name="input_location"></a> [location](#input\\_location)' wird zu 'location':
    HTML-Tags weg, Links auf ihren Text gekürzt, Escapes aufgelöst, Leerraum zusammengefasst.
    Bleibt nichts übrig (Überschrift nur aus einem Anker), kommt der Originaltext zurück:
    eine hässliche Überschrift ist besser als eine leere.
    """
    cleaned = HTML_TAG.sub('', title)
    # Das Ziel eines Links fällt komplett weg, auch wenn darin ein Escape steht
    cleaned = MARKDOWN_LINK.sub(r'\1', cleaned)
    cleaned = MARKDOWN_ESCAPE.sub(r'\1', cleaned)
    cleaned = ' '.join(cleaned.split())
    return cleaned or title


def _sections_text(text: str) -> list[Section]:
    """Art 'text': der ganze Text ist ein Abschnitt; geteilt wird nur, wenn er zu groß ist."""
    return [Section(text)]


def _sections_markdown(text: str) -> list[Section]:
    """Art 'markdown': neuer Abschnitt an jeder Überschrift '#' bis '###'.

    meta['headings'] ist der Pfad der Überschriften, z. B. ['Modul', 'Inputs'].
    Zeilen in Code-Blöcken werden nicht als Überschrift gewertet.
    """
    sections: list[Section] = []
    lines: list[str] = []
    path: list[tuple[int, str]] = []   # (Ebene, Text) der offenen Überschriften
    in_code = False

    def close_section() -> None:
        sections.append(Section('\n'.join(lines), {'headings': [title for _, title in path]}))

    for line in text.split('\n'):
        if line.lstrip().startswith(MARKDOWN_FENCE):
            in_code = not in_code
        match = None if in_code else MARKDOWN_HEADING.match(line)
        if match:
            close_section()
            lines = []
            level = len(match.group(1))
            # Gleich tiefe oder tiefere Überschriften sind damit zu Ende
            path = [(lvl, title) for lvl, title in path if lvl < level]
            path.append((level, clean_heading(match.group(2).rstrip('#').strip())))
        lines.append(line)
    close_section()
    # Der Teil vor der ersten Überschrift ist oft leer; _pack lässt leere Stücke weg
    return _attach_small_sections(sections)


def _attach_small_sections(sections: list[Section]) -> list[Section]:
    """Abschnitte ohne eigenen Inhalt wandern vor den nächsten Abschnitt.

    Sonst entstünden Stücke wie '## Inputs' (2 Token) oder '## Required Inputs / The
    following input variables are required:' (11 Token), deren Embedding nichts findet.
    Der nächste Abschnitt behält seine meta; deren Pfad enthält die Überschrift ohnehin.
    """
    result: list[Section] = []
    pending = ''
    for index, section in enumerate(sections):
        following = sections[index + 1] if index + 1 < len(sections) else None
        if following is not None and _attaches_to(section, following):
            pending += section.text.strip('\n') + PARAGRAPH_SEPARATOR
            continue
        result.append(Section(pending + section.text, section.meta))
        pending = ''
    return result


def _attaches_to(section: Section, following: Section) -> bool:
    """
    Wandert `section` vor `following`? Nur wenn sie kleiner als MIN_SECTION_TOKENS ist
    (das gilt auch für eine Überschrift ohne Text) und `following` ein Unterkapitel ist.
    Vor ein Nachbarkapitel ('## Outputs / No outputs.' vor '## Modules') gehört sie nicht,
    sonst stünde sie unter der falschen Überschrift.
    """
    if not section.text.strip():
        return False   # leerer Vorspann: lässt _pack ohnehin weg
    return count_tokens(section.text) < MIN_SECTION_TOKENS and _is_subsection(following, section)


def _is_subsection(child: Section, parent: Section) -> bool:
    """Liegt `child` unter `parent`? ['A', 'B', 'C'] liegt unter ['A', 'B']."""
    parent_path, child_path = parent.meta['headings'], child.meta['headings']
    return len(child_path) > len(parent_path) and child_path[:len(parent_path)] == parent_path


def kind_for_path(path: str) -> str:
    """Art einer Datei aus ihrer Endung: 'main.tf' -> 'terraform', 'LICENSE' -> 'text'."""
    return KIND_BY_SUFFIX.get(PurePosixPath(path).suffix.lower(), 'text')


def _sections_terraform(text: str) -> list[Section]:
    """Art 'terraform': neuer Abschnitt an jedem Block der obersten Ebene.

    meta['block'] nennt den Block, z. B. 'resource azurerm_databricks_workspace.this'.
    """
    return _split_at_starts(text, _terraform_block_name, 'block')


def _sections_yaml(text: str) -> list[Section]:
    """Art 'yaml': neuer Abschnitt an jedem Schlüssel der obersten Ebene; meta['key'] nennt ihn."""
    return _split_at_starts(text, _yaml_key_name, 'key')


def _split_at_starts(text: str, name_of: Callable[[str], str | None], meta_key: str) -> list[Section]:
    """Neuer Abschnitt an jeder Zeile, für die name_of() einen Namen liefert.

    Text vor dem ersten Start (Lizenz-Kommentar o. ä.) gehört zum ersten Abschnitt,
    Kommentare direkt über einem Start wandern mit in dessen Abschnitt.
    """
    sections: list[Section] = []
    lines: list[str] = []
    name: str | None = None   # Name des Abschnitts, zu dem `lines` gerade gehört

    for line in text.split('\n'):
        new_name = name_of(line)
        if new_name is not None:
            if name is not None:   # vor dem ersten Start: Vorspann einfach weitersammeln
                comments = _trailing_comments(lines)
                sections.append(Section('\n'.join(lines[:len(lines) - len(comments)]), {meta_key: name}))
                lines = comments
            name = new_name
        lines.append(line)
    sections.append(Section('\n'.join(lines), {meta_key: name} if name else {}))
    return sections


def _terraform_block_name(line: str) -> str | None:
    match = TERRAFORM_BLOCK.match(line)
    return _block_name(match.group(1), match.group(2)) if match else None


def _yaml_key_name(line: str) -> str | None:
    match = YAML_KEY.match(line)
    return match.group(1).strip('"\'') if match else None


def _block_name(block_type: str, labels: str) -> str:
    """'resource', ' "azurerm_x" "this" ' -> 'resource azurerm_x.this'; 'locals' bleibt 'locals'."""
    names = re.findall(r'"([^"]*)"|([\w-]+)', labels)
    parts = [quoted or bare for quoted, bare in names]
    return f'{block_type} {".".join(parts)}' if parts else block_type


def _trailing_comments(lines: list[str]) -> list[str]:
    """Die Kommentarzeilen am Ende von `lines` ohne Leerzeile dazwischen."""
    count = 0
    for line in reversed(lines):
        if not line.lstrip().startswith(COMMENT_PREFIXES):
            break
        count += 1
    return lines[len(lines) - count:] if count else []


def _combine_meta(metas: list[dict[str, Any]]) -> dict[str, Any]:
    """meta eines Stücks aus mehreren Abschnitten: die des ersten, dazu alle Blöcke bzw. Schlüssel."""
    meta = dict(metas[0]) if metas else {}
    for single, combined in COMBINED_META_KEYS.items():
        names = [m[single] for m in metas if single in m]
        if names:
            meta[combined] = list(dict.fromkeys(names))   # Reihenfolge behalten, doppelte weg
    return meta


# Art -> Funktion, die den Text in Abschnitte teilt
_SECTION_SPLITTERS = {
    'text': _sections_text,
    'markdown': _sections_markdown,
    'terraform': _sections_terraform,
    'yaml': _sections_yaml,
}
# Arten, bei denen kleine Abschnitte nicht zu einem Stück zusammengefasst werden
_KEEP_SECTIONS_APART = {'markdown'}


def _pack(sections: list[Section]) -> list[Chunk]:
    """Fasst Abschnitte gierig zusammen, solange das Stück höchstens MAX_TOKENS hat."""
    chunks: list[Chunk] = []
    current_text = ''
    current_metas: list[dict[str, Any]] = []   # meta aller Abschnitte im aktuellen Stück

    def flush() -> None:
        if current_text.strip():  # leere Stücke weglassen
            chunks.append(Chunk(current_text, count_tokens(current_text), _combine_meta(current_metas)))

    for section in sections:
        for piece in _split_oversized(section.text):
            piece = piece.strip('\n')   # Leerzeilen am Rand; verbunden wird mit genau einer
            if not piece.strip():
                continue
            candidate = f'{current_text}{PARAGRAPH_SEPARATOR}{piece}' if current_text else piece
            if current_text and count_tokens(candidate) <= MAX_TOKENS:
                current_text = candidate
                if section.meta not in current_metas:
                    current_metas.append(section.meta)
            else:
                # Passt nicht mehr dazu (oder es ist das erste Teil): neues Stück beginnen
                flush()
                current_text, current_metas = piece, [section.meta]
    flush()
    return chunks


def _split_oversized(text: str) -> list[str]:
    """Teilt einen zu großen Text in Teile mit höchstens MAX_TOKENS: Leerzeilen, Zeilen, Mitte."""
    if count_tokens(text) <= MAX_TOKENS:
        return [text]
    for separator in (PARAGRAPH_SEPARATOR, '\n'):
        parts = [part for part in text.split(separator) if part.strip()]
        if len(parts) > 1:
            return _join_greedy(parts, separator)
    # Eine einzige riesige Zeile (z. B. minifiziertes JSON): in der Mitte halbieren
    middle = len(text) // 2
    return _split_oversized(text[:middle]) + _split_oversized(text[middle:])


def _join_greedy(parts: list[str], separator: str) -> list[str]:
    """Verbindet Teile wieder, solange es passt; zu große Teile werden vorher weiter geteilt."""
    pieces: list[str] = []
    current = ''
    for part in parts:
        for small in _split_oversized(part):
            candidate = f'{current}{separator}{small}' if current else small
            if count_tokens(candidate) <= MAX_TOKENS:
                current = candidate
            else:
                pieces.append(current)
                current = small
    if current:
        pieces.append(current)
    return pieces
