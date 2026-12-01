"""Local editor, configuration importer and layout solver."""
import sys

if sys.version_info < (3, 9):
    raise SystemExit('需要 Python 3.9 或更新版本。当前版本为 {}.{}，请用较新的 Python 创建虚拟环境。'
                     .format(*sys.version_info[:2]))
