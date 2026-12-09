"""Entry point: python app.py"""
from src.ui.gradio_app import create_app

if __name__ == "__main__":
    create_app().launch()