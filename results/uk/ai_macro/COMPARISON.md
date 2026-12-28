# Published UK AI macro claims and OG-UK counterparts

Counterparts: `dashboard/src/data/surprise2027.json` in https://github.com/PolicyEngine/uk-growth-with-ai at `39d7e05e`. OG-UK d0e6ae5 on OG-Core 0.17.0 with a time-varying capital share; zeta_K = 0.1; AI unannounced from 2027.

| Publisher | Claim | Where | Period | Published | OG-UK | Status | Note |
|---|---|---|---|---:|---:|---|---|
| OBR | obr_gdp_growth_2027_30 (percent_per_year) | UK; March 2026 EFO, para 1.9 | 2027-2030 | 1.60 | 1.57 | constructed | The model's productivity growth is set to the OBR's 1.0% a year, so this tests population and labour input, not productivity. |
| OBR | obr_potential_growth_2030 (percent_per_year) | UK; March 2026 EFO, para 2.10 | 2030 | 1.50 | 1.77 | concept_mismatch | The model figure is its balanced-growth rate: productivity plus growth of the population aged 21 to 100. The OBR's labour supply grows more slowly because of ageing. |
| OBR | obr_displacement_gdp (percent) | UK; March 2026 EFO, Box 2.2 (pp.30-31) and para 6.18: GDP unchanged | 2030 | 0.00 | 0.01 | concept_mismatch (imposed) | Agreement is imposed: this arm sets output at given inputs so that 2030 GDP equals the path. It is not validation. The model has no unemployment, which the OBR scenario raises to 5.5%. |
| Korinek et al. | korinek_substantial_gdp (percent) | US; Economic scenarios for transformative AI, Table 3 (p.31), substantial | 2030 | 8.30 | 4.88 | concept_mismatch | US claim, UK model, same two inputs. Capital supply is much less elastic in the model than in the source, and the UK path already contains some AI. |
| IMF | imf_ai_output_y5 (percent) | UK; SIP/2026/072, Table 1 (p.29), baseline | year 5 of adoption | 3.26 | 0.93 | concept_mismatch | Year 5 of adoption is matched to 2031. The study's input is a 0.4% gain held after 2030; the IMF's TFP gain is 0.53% at year 5 and still rising. The IMF measures against no AI, the study against a path that already contains some. |
| IMF | imf_ai_output_y10 (percent) | UK; SIP/2026/072, Table 1 (p.29), baseline | year 10 of adoption | 7.96 | 0.91 | concept_mismatch | Year 10 is matched to 2036. The study holds its input after 2030, while the IMF's TFP gain reaches 1.40%, so the two diverge by design. |
| IMF | imf_regulatory_reform_y5 (percentage_points) | UK; SIP/2026/072, Table 1 (p.29), regulatory reform | year 5 of adoption | 1.24 | — | not_computed | The IMF removes half of an estimated regulatory limit on AI use. No PolicyEngine model has solved this policy yet. |
| IMF | imf_regulatory_reform_y10 (percentage_points) | UK; SIP/2026/072, Table 1 (p.29), regulatory reform | year 10 of adoption | 1.72 | — | not_computed | As at year 5. |
| IMF | imf_skills_investment_y5 (percentage_points) | UK; SIP/2026/072, Table 1 (p.29), skills investment | year 5 of adoption | 0.83 | — | not_computed | The IMF halves the AI wage premium. No PolicyEngine model has solved this policy yet. |
| IMF | imf_skills_investment_y10 (percentage_points) | UK; SIP/2026/072, Table 1 (p.29), skills investment | year 10 of adoption | 1.58 | — | not_computed | As at year 5. |
