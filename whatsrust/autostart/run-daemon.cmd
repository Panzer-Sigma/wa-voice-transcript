@echo off
rem WhatsRust daemon supervisor: started hidden at logon by the "WhatsRust Daemon" scheduled task.
rem Restarts the daemon if it exits. whatsapp.db.instance.lock prevents duplicate instances.
cd /d "%~dp0..\.."
:loop
if exist daemon.out.log move /y daemon.out.log daemon.out.prev.log >nul
if exist daemon.err.log move /y daemon.err.log daemon.err.prev.log >nul
target\release\whatsrust.exe < NUL > daemon.out.log 2> daemon.err.log
timeout /t 15 /nobreak >nul
goto loop
