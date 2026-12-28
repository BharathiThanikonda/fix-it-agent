from fastapi import FastAPI

app = FastAPI()


@app.get("/")
def home():
    return {"message": "Hello from the demo app"}


@app.get("/health")
def health():
    return {"status": "ok"}
