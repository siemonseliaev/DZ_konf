@echo off
chcp 65001 >nul
python src\DZ.py < example_gateway.cfg > out.toml
pause