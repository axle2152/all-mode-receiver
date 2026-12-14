#!/usr/bin/env python3
"""
test_code.py - checks on the radio's source itself (needs neither GNU Radio nor a dongle)

    python3 tests/test_code.py

For every module in radio/ (and the add-ons, the bench tools and the launcher), with Python's own
symtable and ast, nothing run:
  - no name used that's defined nowhere (a function or import moved, renamed or forgotten)
  - no import that's not used
  - no method defined twice in one class: the later one silently replaces the earlier, which is
    how a refactor once lost the receivers' meter readings (the trace tool caught it)
"""
import ast
import builtins
import glob
import os
import symtable
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
failed = 0


def check(name, ok, detail=''):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:44s} {detail}")


def files():
    pats = ['radio/**/*.py', 'addons/*/*/*.py', 'addons/*/*.py', '*.py']
    out = sorted({f for p in pats for f in glob.glob(os.path.join(REPO, p), recursive=True)})
    return [f for f in out if '__pycache__' not in f]


def undefined(src, path):
    """Names a function or the module reads that nothing defines (not built in, not imported)."""
    top = symtable.symtable(src, path, 'exec')
    defined = {s.get_name() for s in top.get_symbols()
               if s.is_assigned() or s.is_imported() or s.is_namespace()}
    known = defined | set(dir(builtins)) | {'__file__', '__name__', '__doc__'}
    out = []

    def walk(t):
        for s in t.get_symbols():
            if (s.is_global() or t is top) and s.is_referenced() and s.get_name() not in known:
                out.append(f'{t.get_name()}: {s.get_name()}')
        for c in t.get_children():
            walk(c)
    walk(top)
    return out


def unused_imports(tree):
    imported = {}
    for n in tree.body:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                if a.name != '*':
                    imported[(a.asname or a.name).split('.')[0]] = n.lineno
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    exported = set()
    for n in tree.body:                         # names listed in __all__ count as used
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '__all__' for t in n.targets):
            exported = {e.value for e in getattr(n.value, 'elts', []) if isinstance(e, ast.Constant)}
    return sorted(k for k in imported if k not in used and k not in exported)


def twice(tree):
    out = []
    for c in ast.walk(tree):
        if isinstance(c, ast.ClassDef):
            seen = set()
            for n in c.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if n.name in seen and not any(isinstance(d, ast.Attribute) and d.attr in ('setter', 'deleter')
                                                  for d in n.decorator_list):
                        out.append(f'{c.name}.{n.name}')
                    seen.add(n.name)
    return out


def main():
    paths = files()
    print(f'{len(paths)} files')
    und, unu, dup = [], [], []
    for p in paths:
        src = open(p, encoding='utf-8').read()
        rel = os.path.relpath(p, REPO)
        tree = ast.parse(src, rel)
        und += [f'{rel}: {x}' for x in undefined(src, rel)]
        if '/__init__.py' not in p and not p.endswith('__init__.py'):   # a package re-exports
            unu += [f'{rel}: {x}' for x in unused_imports(tree)]
        dup += [f'{rel}: {x}' for x in twice(tree)]
    check('no name used that is defined nowhere', not und, '; '.join(und[:5]))
    check('no import unused', not unu, '; '.join(unu[:5]))
    check('no method defined twice in a class', not dup, '; '.join(dup[:5]))
    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
