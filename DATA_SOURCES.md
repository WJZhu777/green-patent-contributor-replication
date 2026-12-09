# Data sources and field dictionary

The public example consists entirely of author-created synthetic values. The actual company-level tables, application index, frozen source copies and internal analysis outputs are held by the research team. The links below provide source documentation and publicly searchable records. Access to the original company extracts and exact patent snapshot depends on the source terms and availability.

## Sources used in the study

| Source | Role and relevant fields | Access |
|---|---|---|
| Listed-company ownership-status extract, 2016 slice | Defines listed Shanghai and Shenzhen A-share manufacturing parents. Supplies stock code (`Stkcd`), industry code (`IndustryCode`), industry name (`IndustryName`) and stock short name (`ShortName`). | The publisher of the archived extract has not been independently identified. The extract is held locally. |
| [CSMAR](https://www.csmar.com/), Financial Indicators table `BDT_FinIndex` | Cross-checks the end-2016 cohort and industry codes using `Stkcd`, `IndustryCode1`, the reporting date and consolidated statements. | Provider access. |
| Listed Company Registration Locations, 1991–2023 workbook | Cross-checks listing years and delisting dates; its fields are not included in the firm–window table. | The publisher of the archived workbook has not been independently identified. |
| [East Money Data Center](https://data.eastmoney.com/) | Company profiles retrieved on 26 November 2026, report `RPT_F10_BASIC_ORGINFO`. Links `SECURITY_CODE` to the parent's legal name `ORG_NAME` for primary applicant matching. | Public source pages. The study's profile extract is held locally. |
| [CNRDS Green Patent Research Database](https://www.cnrds.com/Home/Login) | Two citation extracts supply supplemental names for a sensitivity check. The input fields include `Scode`, `Apgrdt`, `Cibygrnum`, `Cibynum`, `Ftyp`, `Cibyapt` and `Tyinvet`. A supplemental name alone does not qualify an application for the main sample. | Provider access. |
| [CNIPA Patent Search and Analysis System](https://pss-system.cponline.cnipa.gov.cn/) | CNIPA published the underlying invention records. The analysis uses a nationwide May 2025 archival snapshot with applicant names, document and application identifiers, application year, IPC and primary IPC. It combines the matched records' codes at the parent–application level. | Public search for individual records. A public download for the exact snapshot has not been verified. CNIPA describes a separate [historical bulk-data application route](https://www.cnipa.gov.cn/jact/front/mailpubdetail.do?sysid=12&transactId=537309). |
| [WIPO IPC Green Inventory](https://www.wipo.int/classifications/ipc/green-inventory/) | Archived October 2026 inventory. Code-based matching applies the published places and ranges, with a sensitivity check using hierarchy links for named subgroups. | Public documentation. The study uses the frozen inventory snapshot. |
| [CNIPA Green Technology Classification, 2023](https://www.cnipa.gov.cn/art/2023/8/30/art_75_187105.html) and WIPO [2023.01 IPC hierarchy](https://www.wipo.int/classifications/data/ipc/ITSupport_and_download_area/20230101/MasterFiles/ipc_scheme_20230101.zip) and [2020.01 IPC hierarchy](https://www.wipo.int/classifications/data/ipc/ITSupport_and_download_area/20200101/MasterFiles/ipc_scheme_20200101.zip) | The strict measure uses the fully covered entries and evaluates exclusions against the application's complete code set. The archived hierarchies also identify unresolved historical matches. | Public from the issuing organisations. |
| [WIPO Green Technology Inventory for Statistical Use](https://www.wipo.int/documents/d/ip-statistics/docs-en-green-ipc-technology.xlsx) | Version 08/2026. Listed subgroups match exactly. Listed main groups and higher places cover their descendants. | Public source workbook. Exact version is checked by the script. |
| Study case files and classification judgments | Original case counts, selected text and frozen case judgments support extended diagnostics. These depend on the dated matched index and archival inputs. | Held by the research team. They are unnecessary for the core command. |

## Firm–window table

One row represents a listed parent and a three-year window. The identifier is a string with six digits in the study data so that leading zeros survive. The synthetic file uses fictitious IDs prefixed with `SIM`. A zero application count means no filing was observed under that matching scope.

| Field | Direct origin and calculation |
|---|---|
| `firm` | Stock code from the 2016 ownership-status extract. CSMAR independently checks the cohort. |
| `industry` | Baseline 2016 industry code from the ownership-status extract. CSMAR checks the code. |
| `industry_name` | 2016 industry label from the ownership-status extract. |
| `name_2016` | 2016 stock short name from the ownership-status extract. This label is for display. Legal names used for matching come from East Money profiles. |
| `start` | Author-defined window opening year, 2017 or 2020. |
| `end` | Author-defined closing year, `start + 2`. |
| `apps` | Author count of distinct primary-name parent–application pairs linked to the nationwide CNIPA records, including records without usable IPC. |
| `known` | Author count of those pairs with a usable IPC symbol. This is the common denominator. |
| `wipo` | Author count of pairs qualifying under the legacy WIPO inventory. |
| `strict` | Author count of pairs qualifying under the fully covered 2023 CNIPA rules. |
| `gtis` | Author count of pairs qualifying under the WIPO statistical inventory. |
| `both` | Author count of pairs jointly labelled positive under `wipo` and `strict`. |
| `vintage_unresolved` | Author count of classifiable pairs with an unresolved historical IPC hierarchy and no strict CNIPA match. |
| `partial_only` | Author count of primary-name pairs matching a partial CNIPA entry but no fully covered entry. Used beyond the core run. |
| `supp_apps` | Author count of pairs found only with additional CNRDS-derived names. Used beyond the core run. |
| `supp_known` | Count of supplemental-only pairs with usable IPC. Used beyond the core run. |
| `supp_wipo` | Count of supplemental-only pairs labelled positive under the legacy WIPO inventory. Used beyond the core run. |

The core program reads the first thirteen fields. The locked study input contains 1,904 parents and 3,808 firm–window rows. The synthetic CSV follows the core schema and contains no value copied from those rows.

## Matched application index

| Field | Direct origin and calculation |
|---|---|
| `firm` | Cohort stock code associated with the matched applicant name. |
| `app` | Normalised Chinese application number from the patent snapshot. |
| `year` | Filing year from the patent snapshot. |
| `profile` | Author flag showing whether the parent had a primary profile-name match in at least one matched document. Zero denotes supplemental-name-only. |
| `offset` | Byte position of the retained reference row in the exact local snapshot. |
| `ipc` | Sorted set of normalised IPC symbols across matched records, including the recorded primary IPC. |

The index is ordered by parent and application number. The original index is needed for time-window and rule-level diagnostics. The source snapshot is needed to reconstruct the matches.

## Full analytical sequence

The commands below are for an authorised copy of the study inputs. The expected positions and names are defined in [portfolio_paths.py](03_code/portfolio_paths.py). Run from the repository root with writable project-local output directories (`02_processed_data`, `04_figure_output`, `05_table_output` and `06_model_output`). Preparing the original matches requires `rg` (ripgrep) and a `tar` implementation that reads 7z archives. The raw patent scan reads about 98.6 GB. The original full run also uses frozen case inputs described in the data dictionary. The scripts check hashes of the archival classification files and related run inputs where required.

```sh
python -B -X utf8 03_code/build_portfolio_names.py
python -B -X utf8 03_code/build_portfolio_applications.py
python -B -X utf8 03_code/classify_portfolio_applications.py
python -B -X utf8 03_code/model_industry_portfolios.py
python -B -X utf8 03_code/analyze_portfolio_robustness.py
python -B -X utf8 03_code/analyze_portfolio_ranking.py
python -B -X utf8 03_code/audit_portfolio_measurement.py
python -B -X utf8 03_code/report_industry_portfolios.py --tables-only
python -B -X utf8 03_code/report_industry_portfolios.py --figure-only
```

The two-window comparison, the nine shorter windows and the missing-IPC, historical-name and code-rule diagnostics are separate stages. The reporting script generates analytical table exports and the two quantitative figures. The Word manuscript and its workflow illustration are maintained separately. Use the two documented reporting options for the current manuscript.
