from app.config import Settings
from app.db.connections import Connections
from app.events.worker import process_outbox

if __name__ == "__main__":
    db = Connections(Settings())
    try:
        print(process_outbox(db.sql, graph_driver=db.graph, graph_settings=Settings()))
    finally:
        db.close()
