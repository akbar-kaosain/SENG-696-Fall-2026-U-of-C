"""Project layout discovery, class index, dependency context and related tests."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .java_analysis import JavaClassInfo, analyze_source, estimate_tokens

SKIP_DIRS = {".git", "target", "build", "out", ".idea", ".gradle", "node_modules", ".refagent"}


def _is_test_path(p: Path) -> bool:
    parts = [x.lower() for x in p.parts]
    if "src" in parts:
        i = len(parts) - 1 - parts[::-1].index("src")
        if i + 1 < len(parts) and parts[i + 1] == "test":
            return True
    name = p.stem
    return name.endswith("Test") or name.endswith("Tests") or name.startswith("Test") or "test" in parts


@dataclass
class ProjectIndex:
    root: Path
    main_files: dict[str, Path] = field(default_factory=dict)      # qualified name -> path
    test_files: dict[str, Path] = field(default_factory=dict)
    infos: dict[str, JavaClassInfo] = field(default_factory=dict)  # qualified name -> info
    by_simple: dict[str, list[str]] = field(default_factory=dict)  # simple name -> qualified names

    @classmethod
    def build(cls, root: str | Path) -> "ProjectIndex":
        root = Path(root).resolve()
        idx = cls(root)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                if not fn.endswith(".java") or fn in ("package-info.java", "module-info.java"):
                    continue
                p = Path(dirpath) / fn
                try:
                    src = p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                info = analyze_source(src, str(p))
                if not info.name:
                    continue
                q = info.qualified_name
                idx.infos[q] = info
                (idx.test_files if _is_test_path(p.relative_to(root)) else idx.main_files)[q] = p
                idx.by_simple.setdefault(info.name, []).append(q)
        return idx

    # ------------------------------------------------------------------ queries
    def resolve(self, name: str) -> str | None:
        """Resolve a qualified name, simple name, or file path to a qualified name."""
        if name in self.infos:
            return name
        if name.endswith(".java"):
            p = Path(name).resolve() if Path(name).exists() else (self.root / name).resolve()
            for q, path in {**self.main_files, **self.test_files}.items():
                if path == p:
                    return q
        cands = self.by_simple.get(name.split(".")[-1], [])
        cands = [c for c in cands if c in self.main_files]
        return cands[0] if len(cands) == 1 else None

    def _project_refs(self, q: str) -> set[str]:
        info = self.infos[q]
        out = set()
        for simple in info.referenced_types:
            for cand in self.by_simple.get(simple, []):
                if cand != q and cand in self.main_files:
                    out.add(cand)
        return out

    def dependencies_of(self, q: str) -> set[str]:
        """Project classes the target references (outgoing)."""
        return self._project_refs(q)

    def dependents_of(self, q: str) -> set[str]:
        """Project (non-test) classes that reference the target (incoming)."""
        simple = self.infos[q].name
        return {o for o, info in self.infos.items()
                if o != q and o in self.main_files and simple in info.referenced_types}

    def related_tests(self, q: str, limit: int | None = None) -> list[str]:
        """Test classes that reference the target, plus naming-convention matches.

        Naming-convention matches (FooTest, FooTests, TestFoo) come first, then the
        other referencing tests from smallest to largest, cut at `limit`.
        """
        simple = self.infos[q].name
        named, other = [], []
        for t in self.test_files:
            info = self.infos[t]
            if info.kind != "class" or not info.methods or "abstract class" in info.source:
                continue
            if info.name in (simple + "Test", simple + "Tests", "Test" + simple):
                named.append(t)
            elif simple in info.referenced_types:
                other.append(t)
        other.sort(key=lambda t: (len(self.infos[t].source), t))
        out = sorted(named) + other
        return sorted(out[:limit] if limit else out)

    def context_sources(self, q: str, token_budget: int = 6000) -> list[tuple[str, str]]:
        """First-degree dependency context: (qualified name, source) pairs within a token budget.

        Outgoing dependencies come first (they define the API the target uses), then
        incoming dependents (they constrain the target's public API). Smaller files first.
        """
        chosen, used = [], 0
        for group in (self.dependencies_of(q), self.dependents_of(q)):
            for cand in sorted(group, key=lambda c: len(self.infos[c].source)):
                if any(c == cand for c, _ in chosen):
                    continue
                src = self.infos[cand].source
                t = estimate_tokens(src)
                if used + t > token_budget:
                    continue
                chosen.append((cand, src))
                used += t
        return chosen

    def path_of(self, q: str) -> Path:
        return self.main_files.get(q) or self.test_files[q]

    def source_roots(self, tests: bool = False) -> list[Path]:
        """Directories that act as source roots (derived from package declarations)."""
        roots = set()
        files = self.test_files if tests else self.main_files
        for q, p in files.items():
            pkg = self.infos[q].package
            depth = len(pkg.split(".")) if pkg else 0
            r = p.parent
            for _ in range(depth):
                r = r.parent
            roots.add(r)
        return sorted(roots)
