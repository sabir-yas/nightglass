# Deterministic evaluation

- Run: 2026-11-27T20:25:50+00:00
- Commit: b5ea399
- Python: 3.13.7
- Model: none (offline, no API key)

These cases check that the code follows the written rules. The rules and the cases come from the same project, so passing says nothing about clinical accuracy.

**Cases from the first spec: 39/39 passed.** Cases added to cover its gaps: 16/16 passed.

| Group | First spec | Added |
|---|---|---|
| quality | 14/14 | 5/5 |
| scoring | 8/8 | - |
| routing | 6/6 | 5/5 |
| verifier | 11/11 | 6/6 |

## Failures

None.

## Recorded, not counted

- **H10** negation: V9 claim 1: reassurance or negation: 'not'

## Every case

| ID | Case | Origin | Result |
|---|---|---|---|
| Q01 | coverage 0.50 | first spec | pass |
| Q02 | coverage 0.70 | first spec | pass |
| Q03 | coverage exactly 0.60 (288 minutes) | first spec | pass |
| Q04 | same rr for 45 minutes | first spec | pass |
| Q05 | 10% of rows rr 90, scattered, all minutes present | first spec | pass |
| Q06 | temperature 100.6 [degF] | first spec | pass |
| Q07 | temperature 100.6 labeled Cel | first spec | pass |
| Q08 | two patients share an MRN | first spec | pass |
| Q09 | same name and birth date, different MRN | first spec | pass |
| Q10 | one device, two residents, overlapping | first spec | pass |
| Q11 | readings for a discharged resident | first spec | pass |
| Q12 | 2 baseline nights, tonight rr 25.0 | first spec | pass |
| Q13 | only SpO2 is 88, 30 hours old | first spec | pass |
| Q14 | 5 rows timestamped after as_of | first spec | pass |
| Q15 | readings from a device not assigned to the resident | added | pass |
| Q16 | 30 minutes sent twice with different rates | added | pass |
| Q17 | oxygen saturation sent as a fraction | added | pass |
| Q18 | every earlier night is more than 14 days old | added | pass |
| Q19 | tonight's readings carry an unknown record number | added | pass |
| S01 | defaults | first spec | pass |
| S02 | tonight 21.0 | first spec | pass |
| S03 | previous 21.0, tonight 21.0 | first spec | pass |
| S04 | baseline 18.0 (previous 18.0), tonight 25.0 | first spec | pass |
| S05 | SpO2 91, temperature 38.1 Cel | first spec | pass |
| S06 | tonight 20.0 | first spec | pass |
| S07 | tonight 19.9, run on site A and site B | first spec | pass |
| S08 | tonight 21.0, motion 32, SpO2 92 | first spec | pass |
| W01 | comfort care changes the owner | first spec | pass |
| W02 | the same run twice | first spec | pass |
| W03 | watch one night, escalate the next | first spec | pass |
| W04 | a completed task, then a new night | first spec | pass |
| W05 | site B routes a watch differently | first spec | pass |
| W06 | FHIR server unreachable | first spec | pass |
| W07 | bad data two nights running stays one task | added | pass |
| W08 | a shared record number gives each patient their own task | added | pass |
| W09 | comfort care does not move a data problem away from its owner | added | pass |
| W10 | rerunning a night whose task was completed creates nothing | added | pass |
| W11 | priority and owner are never lowered | added | pass |
| H01 | cites a nonexistent fact | first spec | pass |
| H02 | says 28 citing the night rate | first spec | pass |
| H03 | uses 91 but cites only the night rate | first spec | pass |
| H04 | wrong direction | first spec | pass |
| H05 | suggests a diagnosis | first spec | pass |
| H06 | gives treatment advice | first spec | pass |
| H07 | suggested check outside the allowed list | first spec | pass |
| H08 | claim with empty fact_ids | first spec | pass |
| H09 | malformed JSON | first spec | pass |
| H10 | negation | first spec | recorded |
| H11 | correct, fully cited output | first spec | pass |
| H12 | template handoff | first spec | pass |
| H13 | reassurance on a flagged resident | added | pass |
| H14 | wrong number written as words | added | pass |
| H15 | line break that forges a section of the task note | added | pass |
| H16 | invisible character hiding a banned word | added | pass |
| H17 | right number with the wrong unit | added | pass |
| H18 | treatment instruction | added | pass |
