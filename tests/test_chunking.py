"""Tests für das Zerlegen in Stücke (reine Funktionen, ohne DB und Netz)."""
import pytest

from app.services.chunking import MAX_TOKENS, chunk_text, clean_heading, count_tokens, kind_for_path


def _paragraph(number: int) -> str:
    """Ein Absatz mit rund 40 Token, an der Nummer erkennbar."""
    return f'Absatz {number}: ' + 'Der Databricks-Workspace läuft in West Europe. ' * 4


def test_long_document_gives_several_chunks():
    """Langes Dokument: mehrere Stücke, jedes höchstens 800 Token, keines leer."""
    paragraphs = [_paragraph(number) for number in range(60)]
    text = '\n\n'.join(paragraphs)
    assert count_tokens(text) > MAX_TOKENS  # sonst prüft der Test nichts

    chunks = chunk_text(text, 'text')

    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.content.strip()
        assert chunk.token_count <= MAX_TOKENS
        assert chunk.token_count == count_tokens(chunk.content)
    # Nichts geht verloren, und geteilt wird nur zwischen Absätzen
    assert '\n\n'.join(chunk.content for chunk in chunks) == text


def test_short_document_gives_one_chunk():
    """Kurzes Dokument: genau ein Stück mit dem ganzen Inhalt."""
    text = _paragraph(1)
    assert count_tokens(text) < 100

    chunks = chunk_text(text, 'text')

    assert len(chunks) == 1
    assert chunks[0].content == text
    assert chunks[0].meta == {}


def test_single_huge_line_is_split():
    """Notfall: eine Zeile ohne Umbruch, länger als 800 Token, wird trotzdem geteilt."""
    text = 'wort ' * 3000

    chunks = chunk_text(text, 'text')

    assert len(chunks) > 1
    assert all(chunk.token_count <= MAX_TOKENS for chunk in chunks)


@pytest.mark.parametrize('text', ['', '\n\n   \n'])
def test_empty_document_gives_no_chunks(text):
    """Leere Stücke entfallen: aus leerem Text wird kein einziges Stück."""
    assert chunk_text(text, 'text') == []


def test_unknown_kind_is_rejected():
    with pytest.raises(ValueError, match='Unbekannte Art'):
        chunk_text('Hallo', 'pdf')


# --- Markdown ---------------------------------------------------------------

README = """# Databricks-Workspace

Dieses Modul legt einen Azure Databricks Workspace an. Es unterstützt Private Link, kundenseitig verwaltete Schlüssel und Diagnoseeinstellungen für Log Analytics.

## Usage

```hcl
# Beispiel: kein Markdown-Titel, sondern ein Kommentar im Code
module "workspace" {
  source = "Azure/avm-res-databricks-workspace/azurerm"
}
```

## Inputs

Alle Variablen des Moduls. Pflicht sind nur Name, Region und Ressourcengruppe; alles andere hat sinnvolle Standardwerte für eine Produktionsumgebung.

### location

Die Azure-Region.
"""


def test_markdown_two_sections():
    """Zwei Abschnitte: Usage und Inputs in getrennten Stücken, Inputs trägt seine Überschrift."""
    chunks = chunk_text(README, 'markdown')

    usage = [chunk for chunk in chunks if chunk.content.startswith('## Usage')]
    inputs = [chunk for chunk in chunks if chunk.content.startswith('## Inputs')]
    assert len(usage) == 1 and len(inputs) == 1
    assert '## Inputs' not in usage[0].content
    assert usage[0].meta == {'headings': ['Databricks-Workspace', 'Usage']}
    assert inputs[0].meta == {'headings': ['Databricks-Workspace', 'Inputs']}


def test_markdown_heading_inside_code_block_is_ignored():
    """'# Beispiel' im Code-Block beginnt keinen neuen Abschnitt."""
    chunks = chunk_text(README, 'markdown')

    usage = next(chunk for chunk in chunks if chunk.content.startswith('## Usage'))
    assert '# Beispiel' in usage.content
    assert 'module "workspace"' in usage.content


def test_markdown_heading_path():
    """Der Pfad enthält nur die offenen Überschriften: ### unter ##, dann wieder ##."""
    # Jeder Abschnitt mit rund 40 Token: sonst wanderten die kleinen vor ihr Unterkapitel
    text = '\n\n'.join(f'{heading}\n\n{_paragraph(number)}'
                       for number, heading in enumerate(['# A', '## B', '### C', '## D']))

    headings = [chunk.meta['headings'] for chunk in chunk_text(text, 'markdown')]

    assert headings == [['A'], ['A', 'B'], ['A', 'B', 'C'], ['A', 'D']]


def test_markdown_long_section_keeps_headings():
    """Ein zu großes Kapitel wird geteilt, jedes Teil behält die Überschriften."""
    body = '\n\n'.join(_paragraph(number) for number in range(60))
    text = f'# Modul\n\n## Inputs\n\n{body}'

    inputs = [chunk for chunk in chunk_text(text, 'markdown')
              if chunk.meta['headings'] == ['Modul', 'Inputs']]

    assert len(inputs) > 1
    assert all(chunk.token_count <= MAX_TOKENS for chunk in inputs)


def test_markdown_bare_heading_joins_next_section():
    """Eine Überschrift ohne Text wird kein eigenes Stück, sondern steht vor dem nächsten."""
    text = '# Modul\n\n## Inputs\n\n### location\n\nDie Azure-Region.'

    chunks = chunk_text(text, 'markdown')

    assert len(chunks) == 1
    assert chunks[0].content == text
    assert chunks[0].meta == {'headings': ['Modul', 'Inputs', 'location']}


# --- Terraform --------------------------------------------------------------

WORKSPACE_TF = '''resource "azurerm_databricks_workspace" "this" {
  name                = var.name
  location            = var.location
  resource_group_name = var.resource_group_name
  sku                 = "premium"
}

variable "location" {
  type        = string
  description = "Azure-Region, z. B. westeurope."
}
'''


def test_terraform_resource_and_variable():
    """Ressource und Variable: jeder Block ganz in einem Stück, meta nennt die Blöcke."""
    chunks = chunk_text(WORKSPACE_TF, 'terraform')

    assert len(chunks) == 1   # klein genug: beide Blöcke in einem Stück
    assert chunks[0].content == WORKSPACE_TF.strip('\n')
    assert chunks[0].meta == {
        'block': 'resource azurerm_databricks_workspace.this',
        'blocks': ['resource azurerm_databricks_workspace.this', 'variable location'],
    }


def _big_variable(number: int) -> str:
    """Ein Block mit rund 500 Token: zwei passen nicht in ein Stück.

    Die Leerzeile in der Mitte ist Absicht: Wer nur an Leerzeilen teilt (Art 'text'),
    würde die erste Hälfte dieses Blocks noch an das vorige Stück hängen.
    """
    first = '\n'.join(f'    "wert_{number}_{i}" = "beschreibung {i}"' for i in range(15))
    second = '\n'.join(f'    "wert_{number}_{i}" = "beschreibung {i}"' for i in range(15, 30))
    return f'variable "v{number}" {{\n  default = {{\n{first}\n\n{second}\n  }}\n}}'


def test_terraform_block_is_never_split():
    """Kein Block mit höchstens 800 Token wird auf zwei Stücke verteilt."""
    blocks = [_big_variable(number) for number in range(6)]
    assert all(250 < count_tokens(block) <= MAX_TOKENS for block in blocks)

    chunks = chunk_text('\n\n'.join(blocks), 'terraform')

    assert len(chunks) > 1
    for block in blocks:
        assert sum(block in chunk.content for chunk in chunks) == 1
    # Jedes Stück nennt seinen ersten Block
    for chunk in chunks:
        assert chunk.content.startswith(chunk.meta['block'].replace('variable ', 'variable "') + '"')


def test_terraform_comment_belongs_to_next_block():
    """Kommentare direkt über einem Block gehören zu diesem Block, auch bei der Teilung."""
    text = _big_variable(1) + '\n\n' + _big_variable(2) + '\n\n# Region des Workspaces\n' + _big_variable(3)

    chunks = chunk_text(text, 'terraform')

    last = next(chunk for chunk in chunks if chunk.meta['block'] == 'variable v3')
    assert last.content.startswith('# Region des Workspaces\nvariable "v3"')


@pytest.mark.parametrize(('line', 'name'), [
    ('data "azurerm_client_config" "current" {}', 'data azurerm_client_config.current'),
    ('module "workspace" {', 'module workspace'),
    ('provider "azurerm" {', 'provider azurerm'),
    ('output "workspace_id" {', 'output workspace_id'),
    ('locals {', 'locals'),
    ('terraform {', 'terraform'),
])
def test_terraform_block_names(line, name):
    assert chunk_text(line, 'terraform')[0].meta['block'] == name


# --- YAML und Art der Datei -------------------------------------------------

BUNDLE_YML = '''# Bundle für die nächtliche Ladestrecke
bundle:
  name: nightly_etl

include:
  - resources/*.yml

variables:
  catalog:
    description: Unity-Catalog für die Zieltabellen
    default: dev_catalog

targets:
  dev:
    mode: development
    default: true
    workspace:
      host: https://adb-1111111111111111.11.azuredatabricks.net
  prod:
    mode: production
    workspace:
      host: https://adb-2222222222222222.22.azuredatabricks.net
      root_path: /Workspace/Shared/.bundle/${bundle.name}/${bundle.target}
    variables:
      catalog: prod_catalog
    permissions:
      - level: CAN_MANAGE
        group_name: platform-engineers
'''


def test_yaml_small_bundle_file_stays_whole():
    """Kleine Bundle-Datei: rund 200 Token ergeben genau ein Stück."""
    assert 150 < count_tokens(BUNDLE_YML) < 300

    chunks = chunk_text(BUNDLE_YML, 'yaml')

    assert len(chunks) == 1
    assert chunks[0].content == BUNDLE_YML.strip('\n')
    assert chunks[0].meta == {
        'key': 'bundle',   # der Kommentar davor gehört zum ersten Schlüssel
        'keys': ['bundle', 'include', 'variables', 'targets'],
    }


def _big_job(number: int) -> str:
    """Ein Schlüssel der obersten Ebene mit rund 500 Token und Leerzeile in der Mitte."""
    first = '\n'.join(f'    - task_key: task_{number}_{i}\n      notebook_path: ./n{i}.py' for i in range(12))
    second = '\n'.join(f'    - task_key: task_{number}_{i}\n      notebook_path: ./n{i}.py' for i in range(12, 24))
    return f'job_{number}:\n  tasks:\n{first}\n\n{second}'


def test_yaml_splits_only_at_top_level_keys():
    """Große Datei: geteilt wird nur zwischen Schlüsseln der obersten Ebene."""
    keys = [_big_job(number) for number in range(6)]
    assert all(250 < count_tokens(key) <= MAX_TOKENS for key in keys)

    chunks = chunk_text('\n\n'.join(keys), 'yaml')

    assert len(chunks) > 1
    for key in keys:
        assert sum(key in chunk.content for chunk in chunks) == 1
    for chunk in chunks:
        assert chunk.content.startswith(chunk.meta['key'] + ':')


@pytest.mark.parametrize(('path', 'kind'), [
    ('README.md', 'markdown'),
    ('website/docs/r/databricks_workspace.html.markdown', 'markdown'),
    ('examples/default/main.tf', 'terraform'),
    ('terraform.tfvars', 'terraform'),
    ('databricks.yml', 'yaml'),
    ('resources/job.YAML', 'yaml'),   # Groß- und Kleinschreibung egal
    ('LICENSE', 'text'),
    ('src/notebook.py', 'text'),
])
def test_kind_for_path(path, kind):
    assert kind_for_path(path) == kind


def test_markdown_small_section_joins_its_subsection():
    """terraform-docs: '## Required Inputs' mit einem Satz wandert vor sein erstes Unterkapitel."""
    text = ('## Required Inputs\n\nThe following input variables are required:\n\n'
            '### location\n\nDie Azure-Region, z. B. westeurope.')

    chunks = chunk_text(text, 'markdown')

    assert len(chunks) == 1
    assert chunks[0].content == text
    assert chunks[0].meta == {'headings': ['Required Inputs', 'location']}


def test_markdown_small_section_stays_before_sibling():
    """'## Outputs / No outputs.' bleibt allein: Vor ein Nachbarkapitel gehört es nicht."""
    text = '## Outputs\n\nNo outputs.\n\n## Modules\n\n' + _paragraph(1)

    chunks = chunk_text(text, 'markdown')

    assert [chunk.meta['headings'] for chunk in chunks] == [['Outputs'], ['Modules']]
    assert chunks[0].content == '## Outputs\n\nNo outputs.'


@pytest.mark.parametrize(('title', 'expected'), [
    # terraform-docs: Anker, Link und Escape in einer Überschrift
    ('<a name="input_location"></a> [location](#input\\_location)', 'location'),
    ('[Databricks-Workspace](https://github.com/Azure/x) Modul', 'Databricks-Workspace Modul'),
    ('![Logo](logo.png) Übersicht', 'Logo Übersicht'),
    ('input\\_location', 'input_location'),
    ('Required   Inputs', 'Required Inputs'),
    ('Usage', 'Usage'),
])
def test_clean_heading(title, expected):
    assert clean_heading(title) == expected


def test_clean_heading_keeps_original_if_nothing_left():
    """Eine Überschrift nur aus einem Anker wird nicht leer."""
    assert clean_heading('<a name="x"></a>') == '<a name="x"></a>'


def test_markdown_meta_has_clean_headings_but_text_is_unchanged():
    """Szenario 'Überschrift mit Anker und Link': meta bereinigt, Text unverändert."""
    heading = '### <a name="input_location"></a> [location](#input\\_location)'
    text = f'## Required Inputs\n\n{_paragraph(1)}\n\n{heading}\n\n{_paragraph(2)}'

    chunks = chunk_text(text, 'markdown')

    location = [chunk for chunk in chunks if 'Absatz 2' in chunk.content]
    assert len(location) == 1
    assert location[0].meta == {'headings': ['Required Inputs', 'location']}
    assert heading in location[0].content
