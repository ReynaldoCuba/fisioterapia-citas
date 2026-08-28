@echo off
cd /d "C:\Users\reycu\OneDrive\Escritorio\fisioterapia_citas"
call venv\Scripts\activate
start "" http://127.0.0.1:8000/
python manage.py runserver --insecure