@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
title MailChat
pushd "%~dp0" || goto folder_error
if not exist "server\windows.py" goto missing
py -3 -I -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
if not errorlevel 1 goto launcher
python -I -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
if not errorlevel 1 goto python
echo Нужен Python 3.11 или новее. Установите Python для Windows:
echo https://www.python.org/downloads/windows/
echo При установке выберите Add Python to PATH. Затем запустите этот файл снова.
goto failed

:launcher
py -3 -I -X utf8 -u "server\windows.py"
goto result

:python
python -I -X utf8 -u "server\windows.py"

:result
if errorlevel 1 goto failed
popd
exit /b 0

:missing
echo Не найден server\windows.py. Распакуйте весь архив MailChat в одну папку.
goto failed

:folder_error
echo Не удалось открыть папку MailChat. Распакуйте архив на локальный диск.
pause
exit /b 1

:failed
popd
echo Запуск MailChat остановлен.
pause
exit /b 1
