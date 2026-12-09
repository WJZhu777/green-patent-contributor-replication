"""Inputs and canonical destinations for the listed-parent patent study."""
from contextlib import contextmanager
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "01_raw_data"
DATA = ROOT / "02_processed_data"
SOURCES = RAW / "industry_portfolio_sources"
PATENT_DIR = RAW / "中国专利数据库1985-2025.5_全量数据"
PATENTS = PATENT_DIR / "稀缺资源尽快保存防失效-中国专利数据库1985-2025.5.csv"
REFERENCE = PATENT_DIR / "recovery_reference_metadata"
INVENTORY_JS = REFERENCE / "20261022_wipo_green_inventory_main.js"
GTIS = REFERENCE / "20261127_wipo_gtis.xlsx"
SCHEMES = (SOURCES / "cnipa_green_2023.pdf", SOURCES / "ipc_scheme_20230101.zip",
           SOURCES / "ipc_scheme_20200101.zip")
PROFILES = SOURCES / "company_profiles_20261126.json"
JUDGMENTS = SOURCES / "masked_text_judgments.csv"
OWNER = RAW / "上市公司-产权性质-是否国企 [2003-2024]/最终结果-产权性质.dta"
FINANCE = RAW / "a股上市公司财务数据合集（90-25年）(1)/原始数据（dta格式）/财务指标/BDT_FinIndex.dta"
LISTINGS = RAW / "326.上市公司注册地所在地数据（1991-2023年）/上市公司注册地所在地数据（1991-2023年）.xlsx"
VENDOR = RAW / "绿色发明专利"
BASIC = VENDOR / "绿色发明专利引用基本信息.7z"
CITATION = VENDOR / "申请的绿色发明专利的被引用信息.7z"
NAMES = DATA / "industry_portfolio_applicant_names.csv"
APPLICATIONS = DATA / "industry_portfolio_applications.csv.gz"
FIRMS = DATA / "industry_portfolio_firm_windows.csv"
EXAMPLES = DATA / "industry_portfolio_case_documents.csv"
RESULT = ROOT / "06_model_output/industry_portfolios_three_definitions.json"
TABLE = ROOT / "05_table_output/Table_3_Industry_Classification_Comparison.csv"
ALT_FIRMS = DATA / "industry_portfolio_alternate_firm_windows.csv"
ROBUSTNESS = ROOT / "06_model_output/industry_portfolio_robustness.json"
RANKING = ROOT / "06_model_output/industry_portfolio_ranking_stability.json"
MEASUREMENT = ROOT / "06_model_output/industry_portfolio_measurement_diagnostics.json"
PERIODS = (2017, 2020)

def file_hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

@contextmanager
def staged(path):
    """Publish only a complete file, in the destination filesystem."""
    with NamedTemporaryFile(dir=path.parent, prefix=path.stem + "_", suffix=".tmp", delete=False) as f:
        temporary = Path(f.name)
    try:
        yield temporary
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)

TRACE = ROOT / "06_model_output/industry_portfolio_ipc_contributions.csv"
KEY = DATA / "industry_portfolio_masked_sample.csv"
CASE_COUNTS = ROOT / "06_model_output/industry_portfolio_case_counts.json"
