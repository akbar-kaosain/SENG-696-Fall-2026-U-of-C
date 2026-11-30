from pathlib import Path

from refagent.java_analysis import analyze_source, braces_balanced, strip_comments_and_strings
from refagent.metrics import class_metrics, detect_smells, smell_count
from refagent.project import ProjectIndex

ROOT = Path(__file__).resolve().parent.parent
SHOP = ROOT / "examples" / "shop"


def test_strip_comments_keeps_lines():
    src = 'int a = 1; // { not a brace\n/* } */ String s = "}{";\nchar c = \'{\';'
    clean = strip_comments_and_strings(src)
    assert clean.count("\n") == src.count("\n")
    assert "{" not in clean and "}" not in clean


def test_analysis_of_sample_class():
    src = (SHOP / "src/main/java/com/example/shop/OrderService.java").read_text()
    info = analyze_source(src, "OrderService.java")
    assert info.qualified_name == "com.example.shop.OrderService"
    names = {m.name: m for m in info.methods}
    assert set(names) == {"computeTotal", "formatInvoiceLine"}
    assert names["computeTotal"].cyclomatic == 13
    assert names["formatInvoiceLine"].param_count == 5
    smells = {s["smell"] for s in detect_smells(info)}
    assert {"Complex Method", "Long Parameter List", "Magic Number"} <= smells


def test_constructor_and_fields_detected():
    info = analyze_source((SHOP / "src/main/java/com/example/shop/Customer.java").read_text())
    assert info.field_count == 3
    assert any(m.is_constructor and m.name == "Customer" for m in info.methods)


def test_project_index_context_and_tests():
    idx = ProjectIndex.build(SHOP)
    q = "com.example.shop.OrderService"
    assert idx.related_tests(q) == ["com.example.shop.OrderServiceTest"]
    assert idx.dependencies_of(q) == {"com.example.shop.Customer", "com.example.shop.OrderItem"}
    assert idx.resolve("OrderService") == q
    assert [c for c, _ in idx.context_sources(q)][:2] == ["com.example.shop.Customer", "com.example.shop.OrderItem"]


def test_braces_balanced():
    assert braces_balanced("class A { void f() { } }")
    assert not braces_balanced("class A { void f() { }")
