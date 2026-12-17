@echo off
cd /d "%~dp0code"
py -3.12 manage_users.py %*
pause
