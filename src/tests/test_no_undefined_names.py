"""Статический AST-тест: проверка отсутствия неопределённых имён (забытых импортов) во всех модулях src/."""

import ast
import builtins
import os

_BUILTIN_NAMES = set(dir(builtins)) | {
    "__file__", "__name__", "__doc__", "__package__", "__spec__", "__all__", "__cached__", "__loader__",
}


class _ScopeChecker(ast.NodeVisitor):
    def __init__(self):
        self.scopes = []
        self.issues = []

    def _collect_targets(self, node, target_set):
        if isinstance(node, ast.Name):
            target_set.add(node.id)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for elt in node.elts:
                self._collect_targets(elt, target_set)
        elif isinstance(node, ast.Starred):
            self._collect_targets(node.value, target_set)

    def _precollect_defs(self, stmts):
        defs = set()
        for node in stmts:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defs.add(node.name)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if alias.name != "*":
                        defs.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    self._collect_targets(t, defs)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                self._collect_targets(node.target, defs)
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                self._collect_targets(node.target, defs)
                defs |= self._precollect_defs(node.body) | self._precollect_defs(node.orelse)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if item.optional_vars:
                        self._collect_targets(item.optional_vars, defs)
                defs |= self._precollect_defs(node.body)
            elif isinstance(node, ast.If):
                defs |= self._precollect_defs(node.body) | self._precollect_defs(node.orelse)
            elif isinstance(node, ast.Try):
                defs |= self._precollect_defs(node.body) | self._precollect_defs(node.orelse) | self._precollect_defs(node.finalbody)
                for h in node.handlers:
                    if h.name:
                        defs.add(h.name)
                    defs |= self._precollect_defs(h.body)
            elif isinstance(node, ast.While):
                defs |= self._precollect_defs(node.body) | self._precollect_defs(node.orelse)
            elif isinstance(node, ast.NamedExpr):
                defs.add(node.target.id)
        return defs

    def _is_defined(self, name):
        return (name in _BUILTIN_NAMES) or any(name in s for s in reversed(self.scopes))

    def visit_Module(self, node):
        for st in node.body:
            if isinstance(st, ast.ImportFrom) and any(a.name == "*" for a in st.names):
                return
        self.scopes.append(self._precollect_defs(node.body))
        self.generic_visit(node)
        self.scopes.pop()

    def visit_ClassDef(self, node):
        for dec in node.decorator_list:
            self.visit(dec)
        for base in node.bases:
            self.visit(base)
        for kw in node.keywords:
            self.visit(kw.value)
        self.scopes.append(self._precollect_defs(node.body))
        for st in node.body:
            self.visit(st)
        self.scopes.pop()

    def _visit_func(self, node):
        for dec in node.decorator_list:
            self.visit(dec)
        for d in node.args.defaults + [x for x in node.args.kw_defaults if x is not None]:
            self.visit(d)
        arg_names = {a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs}
        if node.args.vararg:
            arg_names.add(node.args.vararg.arg)
        if node.args.kwarg:
            arg_names.add(node.args.kwarg.arg)
        self.scopes.append(arg_names | self._precollect_defs(node.body))
        for st in node.body:
            self.visit(st)
        self.scopes.pop()

    visit_FunctionDef = _visit_func
    visit_AsyncFunctionDef = _visit_func

    def _visit_comp(self, generators, elts):
        comp_defs = set()
        for gen in generators:
            self.visit(gen.iter)
            self._collect_targets(gen.target, comp_defs)
        self.scopes.append(comp_defs)
        for gen in generators:
            for cond in gen.ifs:
                self.visit(cond)
        for e in elts:
            self.visit(e)
        self.scopes.pop()

    def visit_ListComp(self, node): self._visit_comp(node.generators, [node.elt])
    def visit_SetComp(self, node): self._visit_comp(node.generators, [node.elt])
    def visit_GeneratorExp(self, node): self._visit_comp(node.generators, [node.elt])
    def visit_DictComp(self, node): self._visit_comp(node.generators, [node.key, node.value])

    def visit_Lambda(self, node):
        for d in node.args.defaults + [x for x in node.args.kw_defaults if x is not None]:
            self.visit(d)
        arg_names = {a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs}
        if node.args.vararg:
            arg_names.add(node.args.vararg.arg)
        if node.args.kwarg:
            arg_names.add(node.args.kwarg.arg)
        self.scopes.append(arg_names)
        self.visit(node.body)
        self.scopes.pop()

    def visit_NamedExpr(self, node):
        self.visit(node.value)
        if self.scopes:
            self.scopes[-1].add(node.target.id)

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and not self._is_defined(node.id):
            self.issues.append((node.lineno, node.id))


def test_no_undefined_names_in_src():
    src_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    all_issues = []
    for dirpath, dirnames, filenames in os.walk(src_root):
        dirnames[:] = [d for d in dirnames if d not in ("tests", ".mediakeeper", "__pycache__", "sandbox", "docs")]
        for fn in sorted(filenames):
            if not fn.endswith(".py"):
                continue
            fp = os.path.join(dirpath, fn)
            with open(fp, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=fp)
            checker = _ScopeChecker()
            checker.visit(tree)
            for ln, name in checker.issues:
                all_issues.append(f"{os.path.relpath(fp, src_root)}:{ln}: undefined name '{name}'")
    assert not all_issues, "Найдены неопределённые имена:\n" + "\n".join(all_issues)
