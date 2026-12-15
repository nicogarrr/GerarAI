from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.knowledge_graph import knowledge_graph
from app.core.database import Base
from app.models import Company, KnowledgeGraphEdge, KnowledgeGraphNode, Tenant
from app.services.knowledge_graph_service import KnowledgeGraphService


def test_connected_nodes_rank_before_old_isolates_and_stale_edges_do_not_count():
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id='connected-test'))
        db.flush()
        db.info['tenant_id'] = 1
        nodes = [KnowledgeGraphNode(tenant_id=1, node_key=f'n:{i}', node_type='company' if i < 4 else 'principle', label=f'N{i}') for i in range(6)]
        db.add_all(nodes)
        db.flush()
        for source, target, status in [(4, 5, 'active'), (5, 3, 'active'), (0, 1, 'stale'), (0, 2, 'stale')]:
            db.add(KnowledgeGraphEdge(tenant_id=1, from_node_id=nodes[source].id, to_node_id=nodes[target].id, edge_type='linked', status=status))
        db.commit()
        graph = KnowledgeGraphService().graph(db, limit=2)
        assert [node['id'] for node in graph['nodes']] == [nodes[5].id, nodes[3].id]
        assert graph['edge_count'] == 1
        assert graph['total_node_count'] == 6
        assert len(KnowledgeGraphService().graph(db, limit=6)['nodes']) == 6
        # A relation to an excluded type does not inflate in-scope degree.
        scoped = KnowledgeGraphService().graph(db, node_types={'company'}, limit=2)
        assert [node['id'] for node in scoped['nodes']] == [nodes[0].id, nodes[1].id]
        assert scoped['edge_count'] == 0
    engine.dispose()


def test_ticker_graph_includes_active_hubs_one_hop_from_the_company():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id="ticker-tenant"), Tenant(id=2, external_id="other-tenant")])
        companies = [Company(ticker=t, name=t, exchange="NYSE", company_type="operating_company",
                             valuation_model="standard_dcf") for t in ("TCK", "OUT")]
        db.add_all(companies)
        db.flush()
        nodes = [
            KnowledgeGraphNode(tenant_id=tenant, node_key=key, label=key, node_type=kind, company_id=company)
            for tenant, key, kind, company in (
                (1, "anchor", "company", companies[0].id), (1, "kpi", "kpi", companies[0].id),
                (1, "sector", "sector", None), (1, "concept", "concept", None),
                (1, "unrelated", "concept", None), (1, "stale", "sector", None),
                (1, "outside", "company", companies[1].id), (2, "foreign", "sector", None),
            )
        ]
        db.add_all(nodes)
        db.flush()
        for tenant, src, dst, status in (
            (1, 0, 2, "active"), (1, 3, 1, "active"), (1, 2, 4, "active"),
            (1, 0, 5, "stale"), (1, 0, 6, "active"), (2, 0, 7, "active"),
        ):
            db.add(KnowledgeGraphEdge(
                tenant_id=tenant, from_node_id=nodes[src].id, to_node_id=nodes[dst].id,
                edge_type="linked", status=status,
            ))
        db.commit()
        db.info["tenant_id"] = 1
        graph = knowledge_graph(ticker="TCK", limit=10, db=db)
        assert {n["key"] for n in graph["nodes"]} == {"anchor", "kpi", "sector", "concept"}
        assert graph["edge_count"] == 2
        assert graph["total_node_count"] == 4
        assert {n["key"] for n in knowledge_graph(ticker="TCK", node_types="sector", limit=10, db=db)["nodes"]} == {"sector"}
        limited = knowledge_graph(ticker="TCK", limit=1, db=db)
        assert [n["key"] for n in limited["nodes"]] == ["anchor"]
        assert limited["total_node_count"] == 4
    engine.dispose()
