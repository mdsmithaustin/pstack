from fastapi import FastAPI
app = FastAPI()
@app.get("/health")
def unrelated_health():
    return "unrelated"
