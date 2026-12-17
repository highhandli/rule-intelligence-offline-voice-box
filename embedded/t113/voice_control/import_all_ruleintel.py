import importlib, os, sys, traceback
root="/opt/ruleintel/ruleintel"
bad=[]
mods=[]
for fn in sorted(os.listdir(root)):
    if fn.endswith(".py") and fn != "__init__.py":
        mods.append("ruleintel."+fn[:-3])
for mod in mods:
    try:
        importlib.import_module(mod)
    except Exception as exc:
        bad.append((mod,repr(exc)))
print("modules",len(mods),"bad",len(bad))
for mod,exc in bad:
    print(mod,exc)
sys.exit(1 if bad else 0)
