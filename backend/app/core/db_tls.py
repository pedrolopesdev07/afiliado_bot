import ssl
from pathlib import Path


def connection_options(environment):
    if environment != "production":
        return {}
    context = ssl.create_default_context()
    context.load_verify_locations(
        cafile=str(Path(__file__).resolve().parents[2] / "supabase-ca.crt")
    )
    return {"ssl": context}
