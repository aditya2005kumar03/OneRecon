import json
import sqlite3

import httpx
import pandas as pd
import pytest

from app.services.ingestion import IngestionError, fetch_api, read_database, read_file
from tests.synthetic import build, gl_xml


def test_reads_csv_json_xml_excel_and_pipe_txt(tmp_path):
    gl, ma, fa, jm = build()
    (tmp_path / "fa.csv").write_text(fa.to_csv(index=False))
    (tmp_path / "ma.json").write_text(json.dumps({"data": ma.to_dict("records")}))
    (tmp_path / "gl.xml").write_text(gl_xml(gl))
    fa.to_excel(tmp_path / "fa.xlsx", index=False)
    (tmp_path / "jm.txt").write_text(jm.to_csv(index=False, sep="|"))
    assert len(read_file(tmp_path / "fa.csv")) == len(fa)
    assert list(read_file(tmp_path / "ma.json").columns) == list(ma.columns)
    x = read_file(tmp_path / "gl.xml")
    assert len(x) == len(gl) and "gl_account_id" in x.columns
    xl = read_file(tmp_path / "fa.xlsx")
    assert xl.loc[0, "TransactionID"] == fa.loc[0, "TransactionID"]
    assert list(read_file(tmp_path / "jm.txt").columns)[:2] == ["gl_account_id", "ma_customer_key"]


def test_xls_is_supported(tmp_path):
    xlwt = pytest.importorskip("xlwt")
    wb = xlwt.Workbook(); ws = wb.add_sheet("s")
    for j, h in enumerate(["Client", "Client Type"]):
        ws.write(0, j, h)
    ws.write(1, 0, 1); ws.write(1, 1, "Current Ac - Retail")
    wb.save(str(tmp_path / "m.xls"))
    df = read_file(tmp_path / "m.xls")
    assert df.loc[0, "Client"] == "1" and df.loc[0, "Client Type"] == "Current Ac - Retail"


@pytest.mark.parametrize("name,content,msg", [
    ("x.pdf", "hello", "Unsupported"), ("empty.csv", "", "empty"), ("bad.json", "{not json", "Invalid JSON"),
])
def test_bad_files_rejected(tmp_path, name, content, msg):
    p = tmp_path / name
    p.write_text(content)
    with pytest.raises(IngestionError, match=msg):
        read_file(p)


def test_xml_entity_attack_blocked(tmp_path):
    p = tmp_path / "evil.xml"
    p.write_text('<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><r><t><a>&x;</a></t></r>')
    with pytest.raises(IngestionError):
        read_file(p)


def test_api_pagination_and_errors():
    rows = [{"TransactionID": f"{i:04d}", "Amount": str(i)} for i in range(23)]

    def handler(request):
        page, per = int(request.url.params["page"]), int(request.url.params["per_page"])
        total_pages = (len(rows) + per - 1) // per
        return httpx.Response(200, json={"data": rows[(page - 1) * per: page * per], "total_pages": total_pages})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    df, origin = fetch_api({"url": "http://ma.test/api", "data_path": "data", "pagination": {"page_size": 10}}, client)
    assert len(df) == 23 and "3 page(s)" in origin

    bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404, text="nope")))
    with pytest.raises(IngestionError, match="404"):
        fetch_api({"url": "http://ma.test/api", "retries": 1}, bad)
    with pytest.raises(IngestionError, match="http"):
        fetch_api({"url": "ftp://x"})


def test_database_connector_reads_table_and_blocks_writes(tmp_path):
    db = tmp_path / "fa.db"
    con = sqlite3.connect(db)
    pd.DataFrame({"TransactionID": ["A", "B"], "Amount": [1.5, 2.0]}).to_sql("fa_report", con, index=False)
    con.close()
    df, _ = read_database({"url": f"sqlite:///{db}", "table": "fa_report"})
    assert list(df["Amount"]) == ["1.5", "2"]
    df, _ = read_database({"url": f"sqlite:///{db}", "query": "SELECT TransactionID FROM fa_report WHERE Amount > 1.6"})
    assert list(df["TransactionID"]) == ["B"]
    with pytest.raises(IngestionError, match="read-only"):
        read_database({"url": f"sqlite:///{db}", "query": "DELETE FROM fa_report"})
    with pytest.raises(IngestionError, match="Invalid table"):
        read_database({"url": f"sqlite:///{db}", "table": "fa; drop table x"})
    with pytest.raises(IngestionError, match="ENV_NOT_SET_X"):
        read_database({"url": "sqlite:///${ENV_NOT_SET_X}", "table": "t"})
