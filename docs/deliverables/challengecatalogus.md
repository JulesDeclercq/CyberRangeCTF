# Challengecatalogus

Zes challenges, drie categorieën. Maximaal één challenge actief op het platform; teams kiezen uit de actieve challenge.

## Overzicht

| Challenge | Categorie | Kern |
|---|---|---|---|
| WEB-01 Misconfigured Portal | Web | Configuratie- en datalekkage in een webapp |
| WEB-02 Broken Access Workflow | Web | Autorisatie- en workflowmisbruik |
| FOR-01 Suspicious Timeline | Forensics | Logbestanden, metadata en timestamps |
| FOR-02 Layered Evidence | Forensics | Meerdere Bewijslagen over een zaak |
| CRY-01 Weak Key Exchange | Cryptography | Zwak key material en crypto-uitvoer |
| CRY-02 Protocol Misuse | Cryptography | Protocol- en implementatiefouten |

## Flagstructuur

- 10 flags per challenge, genummerd 1–10.
- Punten = vlagnummer (flag 1 = 1 punt … flag 10 = 10 punten); max 55 punten per team per challenge.
- Per team en per run een unieke set van flags; 10 unieke flags per challenge, gegenereerd met een cryptografische RNG.
- Moedeladder per challenge:
  - Flags 1–3: basis, direct herkenbaar.
  - Flags 4–6: applicationniveau.
  - Flags 7–8: combinatie van vóórige aanwijzingen.
  - Flags 9–10: diepe analyse.

## Per challenge

| Challenge | Thema | Inhoud |
|---|---|---|
| WEB-01 | Web | Flags verstopt in data- en configfouten van een portal: onbedoelde blootlegging van instellingen, debugvelden of metadata. |
| WEB-02 | Web | Een workflow waar autorisatiecheck ontbreekt of verkeerd geordend is; de speler vindt de ontbrekende controle en misbruikt de route. |
| FOR-01 | Forensics | Een logreeks met inconsistenten; metadata en timestamps laten een verdacht tijdsverloop zien. |
| FOR-02 | Forensics | Meerdere bewijsbestanden die elkaar versterken; de speler moet lagen combineren tot één coherent beeld. |
| CRY-01 | Cryptography | Zwakke key exchange: herbruikbaar of te kort key material, voorspelbare nietes. |
| CRY-02 | Cryptography | Correcte crypto gebruikt op een verkeerde manier (protocolmisbruik, verkeerde mode, ontbrekende authenticatie). |

## Image- en containermodel

Elke challenge is een afzonderlijk image; de controller bouwt er per start vier identieke containers uit (één per team), elk met `--network none` en de gestelde limieten. Zie de bouw en de 8 controlepunten per image in de [installatiedocumentatie](../deployment/deploy.md#fase-8-challengeimages).
