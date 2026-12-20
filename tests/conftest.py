import os
import sys
import tempfile

# Avant tout import de app.* : config lue à l'import, db.init_db() au import de app.main.
_TMP = tempfile.mkdtemp(prefix='vidsum-tests-')
os.environ['DB_PATH'] = os.path.join(_TMP, 'app.db')
os.environ['COOKIES_PATH'] = os.path.join(_TMP, 'cookies.txt')

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
