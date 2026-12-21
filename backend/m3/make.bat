@echo off
rem Windows shell with the same targets as the Makefile — for environments without make (.\make.bat eval etc.)
setlocal
set PY=.venv\Scripts\python.exe

if "%1"=="eval"        ( %PY% -m eval.harness & goto :eof )
if "%1"=="eval-one"    (
  if "%PR%"=="" ( echo [Error] PR variable required: set PR=pr_003 ^&^& .\make.bat eval-one & goto :eof )
  %PY% -m eval.harness --only %PR% & goto :eof
)
if "%1"=="eval-failed" ( %PY% -m eval.harness --failed & goto :eof )
if "%1"=="reindex"     ( %PY% -m src.ingestion & goto :eof )
if "%1"=="demo"        ( %PY% -m streamlit run app/streamlit_app.py & goto :eof )
if "%1"=="webhook"     ( %PY% -m src.adapters.webhook_adapter & goto :eof )
if "%1"=="test"        ( %PY% -m pytest tests/ -q & goto :eof )

echo Usage: .\make.bat [eval^|eval-one^|eval-failed^|reindex^|demo^|webhook^|test]
echo   eval-one requires the PR variable: set PR=pr_003 ^&^& .\make.bat eval-one
