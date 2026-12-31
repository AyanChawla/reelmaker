@echo off
cd /d %~dp0
python -m venv venv
call venv\Scripts\activate
pip install -r requirements.txt
echo Installing local AI image model support (large download)
pip install torch --index-url https://download.pytorch.org/whl/cu126
pip install diffusers transformers accelerate
pause
