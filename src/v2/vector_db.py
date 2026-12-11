"""Optional PostgreSQL exact vector search. Namespaced immutable corpus, no raw PII."""
import os
class VectorDB:
    def __init__(self, fingerprint, rows, dense):
        import psycopg
        from pgvector.psycopg import register_vector
        self.psycopg=psycopg; self.register=register_vector; self.dsn=os.environ['DATABASE_URL']; self.key=fingerprint
        dim=int(dense.shape[1])
        if dim!=384: raise ValueError('pgvector schema expects 384-dimensional MiniLM embeddings')
        with psycopg.connect(self.dsn) as conn:
            conn.execute('CREATE EXTENSION IF NOT EXISTS vector'); register_vector(conn)
            conn.execute('CREATE TABLE IF NOT EXISTS incident_vectors (corpus text, ticket_id text, embedding vector(384), PRIMARY KEY(corpus,ticket_id))')
            # Atomic rebuild, safe concurrent starts through advisory lock.
            conn.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(self.key,))
            n=conn.execute('SELECT count(*) FROM incident_vectors WHERE corpus=%s',(self.key,)).fetchone()[0]
            if n!=len(rows):
                conn.execute('DELETE FROM incident_vectors WHERE corpus=%s',(self.key,))
                with conn.cursor() as cur:
                    cur.executemany('INSERT INTO incident_vectors VALUES (%s,%s,%s)',[(self.key,r['ticket_id'],v) for r,v in zip(rows,dense)])
    def scores(self,q,ids):
        with self.psycopg.connect(self.dsn) as conn:
            self.register(conn)
            return dict(conn.execute('SELECT ticket_id, 1-(embedding <=> %s) FROM incident_vectors WHERE corpus=%s AND ticket_id=ANY(%s)',(q,self.key,ids)).fetchall())
