"""El feed por empresa debe usar el indice tenant + company + fecha."""

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex

from app.models import NewsEvent


def test_news_event_has_tenant_company_date_index():
    index = next(
        ix for ix in NewsEvent.__table__.indexes
        if ix.name == "ix_news_events_tenant_company_date_id"
    )
    assert [column.name for column in index.columns] == ["tenant_id", "company_id"]
    ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))
    assert "date DESC" in ddl and "id DESC" in ddl
