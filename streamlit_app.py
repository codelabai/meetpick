"""Streamlit Community Cloud 배포용 진입점.

Streamlit Cloud 는 requirements.txt 를 진입점 파일과 같은 폴더에서 찾으므로 저장소 루트에 둔다.
로컬에서는 `streamlit run ui/app.py` 를 써도 동작이 같다.
"""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).parent / "ui" / "app.py"), run_name="__main__")
