import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from dsh import dash, htm, dcc, dbc
from util import log, err
from conf import ks
from mod import notify, mdlImg, session, mdl
from mod.mgr import tskSvc
import conf, db
from flask_socketio import SocketIO

lg = log.get(__name__)


#------------------------------------
# init
#------------------------------------
db.init()

#------------------------------------
app = dash.Dash(
	__name__,
	title=conf.ks.title,
	external_stylesheets=[dbc.themes.BOOTSTRAP, dbc.themes.DARKLY, dbc.icons.BOOTSTRAP],
	meta_tags=[
		{"name": "viewport", "content": "width=device-width, initial-scale=1"},
		{"rel": "icon", "type": "image/x-icon", "href": "/assets/favicon.ico"}
	],
	suppress_callback_exceptions=True,
	use_pages=True,
	pages_folder="pages",
)

#------------------------------------
err.injectCallbacks(app)

import serve
serve.regBy(app)


socketio = SocketIO(app.server, cors_allowed_origins="*", logger=False, engineio_logger=False, async_mode="threading")
tskSvc.setup(socketio)



#========================================================================
import ui
app.layout = htm.Div([

	dcc.Location(id='url', refresh=False),

	# WebSocket connection managed by app.js
	dcc.Store(id=ks.glo.gws),

	notify.render(),
	session.render(),
	*mdl.render(),
	*mdlImg.render(),

	ui.renderHeader(),

	ui.sidebar.layout(),

	htm.Div(dash.page_container, className="page"),
	ui.renderFooter(),

], className="d-flex flex-column min-vh-100")



#========================================================================
if __name__ == "__main__":
	import faulthandler as fh
	fh.enable(file=open(log.log_file, 'a'))

	lg = log.get(__name__)
	try:
		from conf import envs
		lg.info("========================================================================")
		lg.info(f"[Deduper] Start ... ver[{ envs.version }] {'DEBUG Mode' if conf.envs.isDev else ''}")
		lg.info("========================================================================")

		envs.showVars()

		if log.EnableLogFile: lg.info(f"Log recording: {log.log_file}")

		if not envs.offline and (not conf.envs.isDev or os.environ.get('WERKZEUG_RUN_MAIN') == 'true'):
			try:
				import imgs
				lg.info("[model] Ensuring ResNet152 weights are available...")
				imgs.getModel()
			except Exception as e:
				lg.warning(f"[model] Preload failed (will retry on system check): {e}")

		if conf.envs.isDev:
			import dsh
			dsh.registerScss()

			app.run(
				debug=True,
				dev_tools_ui=False,
				dev_tools_hot_reload=True,
				dev_tools_props_check=False,
				dev_tools_silence_routes_logging=True,
				dev_tools_serve_dev_bundles=True,
				host='0.0.0.0',
				port=int(conf.envs.ddupPort)
			)
			# socketio.run(
			#     app.server,
			#     debug=True,
			#     use_reloader=True,
			#     log_output=False,
			#     host='0.0.0.0',
			#     port=int(conf.envs.ddupPort),
			#     allow_unsafe_werkzeug=True
			# )
		else:
			socketio.run(
				app.server,
				debug=False,
				log_output=False,
				host='0.0.0.0',
				port=int(conf.envs.ddupPort),
				allow_unsafe_werkzeug=True
			)
	except Exception as e:
		lg.info("---------------------------------------")
		lg.info(f"Unhandled exception: {type(e).__name__}")
		lg.info("---------------------------------------")
		lg.error(f"detail: {e}")
		lg.info("=======================================")
		raise
	finally:
		import db

		db.close()

		import multiprocessing

		multiprocessing.current_process().close()
		lg.info("---------------------------------------")
		lg.info("Application closed")
		lg.info("========================================================================")
