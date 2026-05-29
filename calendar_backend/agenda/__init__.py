# agenda/__init__.py —— 对外暴露编排器入口 + 火车票查询
from agenda.orchestrator import build_agenda_report
from agenda.train_query import query_trains

__all__ = ["build_agenda_report", "query_trains"]
