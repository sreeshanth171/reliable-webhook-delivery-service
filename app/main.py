from fastapi import FastAPI

from app.config import settings


app = FastAPI(
    title=settings.APP_NAME,
    debug=settings.DEBUG
)


@app.get("/")
def home():
    return {
        "message": "Reliable Webhook Delivery Service is running!"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }