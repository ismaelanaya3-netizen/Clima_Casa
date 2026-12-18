# Lo que va congelado (bytecode en flash: no ocupa el montón de Python hasta que
# se importa, y entonces solo sus objetos, no su código ni sus qstr).
# Queda FUERA, en el VFS: boot.py, main.py, config.py (se edita sin reflashear),
# secrets.py (NUNCA en el firmware), www/ y certs/.
include("$(PORT_DIR)/boards/manifest.py")

_DEV = "$(BOARD_DIR)/../../../device"

package("alerts", base_path=_DEV + "/lib")
package("ble", base_path=_DEV + "/lib")
package("core", base_path=_DEV + "/lib")
package("rtd", files=["__init__.py", "manager.py", "max31865.py", "pt100.py", "setup.py"],
        base_path=_DEV + "/lib")                       # rtd/legacy no se usa
package("storage", base_path=_DEV + "/lib")
package("sync", base_path=_DEV + "/lib")
package("system", base_path=_DEV + "/lib")
package("web", base_path=_DEV + "/lib")
module("app.py", base_path=_DEV)
module("appboot.py", base_path=_DEV)

# Versión y commit del código congelado (lo genera firmware/build.sh).
module("clima_build.py", base_path="$(BOARD_DIR)/../../build/gen")
