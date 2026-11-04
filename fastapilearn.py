from fastapi import FastAPI, HTTPException

from models import Product


app = FastAPI()
products = [Product(id=1, name="laptop", price=1000)]


@app.get("/")
def hello() -> str:
    return "hey"


@app.get("/products/{id}")
def get_product_by_id(id: int) -> Product:
    for product in products:
        if product.id == id:
            return product
    raise HTTPException(status_code=404, detail="Product not found")
