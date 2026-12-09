# Green patent filing shares and firm contributions

Analysis code for comparing three green patent classifications on the same invention filings.

## Run the example

Use Python 3.12. Open a terminal in the repository folder and run

~~~sh
python -m pip install -r requirements.txt
python -B -X utf8 03_code/model_industry_portfolios.py --core examples/firm_windows_synthetic.csv
~~~

The command prints the main statistics and ranking comparisons as JSON. The 52 example rows are synthetic.

## Use the study data

With authorised access to the firm–window table, replace the example CSV path with the path to that table. The actual firm–window data are not publicly available. See the [field dictionary and full workflow](DATA_SOURCES.md) for source links, data requirements and the steps for reproducing the paper's analyses.
