@echo off
chcp 65001 >nul
rem PENSIEVE 설치 + 실행 (Windows)
rem   start.bat          설치(처음 한 번) 후 실행. 업데이트(git pull) 뒤에도 이 파일만 실행하면 됩니다.
rem   start.bat --demo   데모 데이터를 넣고 실행 (이미 데이터가 있으면 넣지 않음)
rem 필요 프로그램: Python 3.10-3.14, Node.js 20 이상
setlocal
cd /d "%~dp0"
if "%PORT%"=="" set PORT=8000

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto :nopython
where npm >nul 2>nul || goto :nonode

if not exist "backend\.venv\Scripts\python.exe" (
  echo.
  echo [1/4] Python 가상환경을 만듭니다
  %PY% -m venv backend\.venv || goto :fail
  backend\.venv\Scripts\python -m pip install --disable-pip-version-check -q --upgrade pip
) else (
  echo.
  echo [1/4] Python 가상환경 확인
)
backend\.venv\Scripts\python -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)" || goto :badpython

echo.
echo [2/4] Python 라이브러리 설치/확인 (웹 서버, 열역학 thermo, chemicals, CoolProp, PDF/엑셀 처리 등 - 처음에는 몇 분 걸립니다)
backend\.venv\Scripts\python -m pip install --disable-pip-version-check -q -r backend\requirements.txt || goto :fail

echo.
echo [3/4] 화면(프런트엔드) 라이브러리 설치/빌드
pushd frontend
call npm install --no-audit --no-fund --loglevel=error || (popd & goto :fail)
call npm run build --silent || (popd & goto :fail)
popd

if /i "%~1"=="--demo" (
  echo.
  echo 데모 데이터를 넣습니다
  backend\.venv\Scripts\python backend\scripts\seed_demo.py
)

echo.
echo [4/4] 서버를 시작합니다 - 브라우저에서 http://localhost:%PORT% 를 여세요 (종료: Ctrl+C)
set "FRONTEND_URL=http://localhost:%PORT%"
start "" "http://localhost:%PORT%"
cd backend
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%
goto :eof

:nopython
echo.
echo [오류] Python 3.10-3.14 를 찾지 못했습니다. https://www.python.org 에서 설치할 때 "Add python.exe to PATH"를 체크한 뒤 다시 실행하세요.
pause
exit /b 1
:badpython
echo.
echo [오류] backend\.venv 의 Python 버전이 3.10-3.14 가 아닙니다. backend\.venv 폴더를 지우고 다시 실행하세요.
pause
exit /b 1
:nonode
echo.
echo [오류] Node.js(npm)를 찾지 못했습니다. https://nodejs.org 에서 LTS 버전을 설치한 뒤 다시 실행하세요.
pause
exit /b 1
:fail
echo.
echo [오류] 설치 중 문제가 생겼습니다. 위의 메시지를 확인하세요.
pause
exit /b 1
