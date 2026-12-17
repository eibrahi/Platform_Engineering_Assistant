# Spec Delta

## ADDED Requirements

### Requirement: Nachfragen bei mehrdeutigem Plattformnamen
Nennt ein Benutzer eine Plattform mit einem Namen, der zu keiner Plattform genau passt, aber zu mehreren teilweise, SHALL der Assistent nachfragen, welche gemeint ist, statt eine auszuwählen. Er MUST NOT in diesem Fall einen Incident vorschlagen. Passt genau eine Plattform, SHALL er in seiner Antwort ihren genauen Namen nennen.

#### Scenario: Zwei mögliche Plattformen
- **WHEN** es die Plattformen DBTX_Production und DBTX_Production_EU gibt und ein Benutzer schreibt "Leg für DBTX_Prod einen Incident an: Test"
- **THEN** antwortet der Assistent mit einer Rückfrage, die beide Namen nennt, pending_approval ist null, und es wurde kein Incident angelegt

#### Scenario: Genau eine passende Plattform
- **WHEN** es nur die Prod-Plattform DBTX_Production gibt und ein Benutzer fragt "Welche Incidents sind bei DBTX_Prod offen?"
- **THEN** nennt die Antwort den Namen DBTX_Production
