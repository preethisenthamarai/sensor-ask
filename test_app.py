import json, pytest
from app import ask, find_anomalies, run_sql, seed, series


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "t.db")
    seed(path)
    return path


def test_select(db):
    assert run_sql("SELECT COUNT(*) FROM readings", db)["rows"][0][0] == 14 * 24 * 3


@pytest.mark.parametrize("sql", ["DELETE FROM readings", "DROP TABLE readings",
                                 "SELECT 1; DELETE FROM readings", "ATTACH 'x.db' AS x"])
def test_writes_blocked(db, sql):
    assert "error" in run_sql(sql, db)


def test_agent_uses_tool(db):
    replies = iter([
        {"tool_calls": [{"id": "1", "type": "function", "function": {
            "name": "run_sql", "arguments": json.dumps({"query": "SELECT MAX(pm25) FROM readings"})}}]},
        {"content": "done"}])
    out = ask("max pm25?", llm=lambda m: next(replies), path=db)
    assert out["answer"] == "done" and len(out["queries"]) == 1


def test_anomalies_and_bad_input(db):
    assert "count" in find_anomalies("north", "pm25", db)
    with pytest.raises(ValueError):
        series("north", "pm25; DROP TABLE readings", db)
