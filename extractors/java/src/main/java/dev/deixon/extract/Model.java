package dev.deixon.extract;

import com.github.javaparser.ast.CompilationUnit;
import com.github.javaparser.ast.Modifier;
import com.github.javaparser.ast.Node;
import com.github.javaparser.ast.body.BodyDeclaration;
import com.github.javaparser.ast.body.ClassOrInterfaceDeclaration;
import com.github.javaparser.ast.body.EnumDeclaration;
import com.github.javaparser.ast.body.FieldDeclaration;
import com.github.javaparser.ast.body.RecordDeclaration;
import com.github.javaparser.ast.body.TypeDeclaration;
import com.github.javaparser.ast.body.VariableDeclarator;
import com.github.javaparser.ast.expr.AnnotationExpr;
import com.github.javaparser.ast.expr.NormalAnnotationExpr;
import com.github.javaparser.ast.expr.SingleMemberAnnotationExpr;
import com.github.javaparser.ast.type.ClassOrInterfaceType;

import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

/** What the extractor collects: classes and their fields, functions, starts, imports, call counts. */
final class Model {
    final Path root;
    final Map<String, ClassInfo> classes = new TreeMap<>();
    final Map<String, Fn> functions = new TreeMap<>();
    final List<Map<String, Object>> starts = new ArrayList<>();
    final List<Map<String, Object>> typedArgs = new ArrayList<>();
    /** One overload of a method: its parameter types as written, and whether it is varargs. */
    static final class Overload {
        final List<String> params = new ArrayList<>();
        boolean varargs;
    }
    /** Method q -> its overloads in walk order (the fallback proves the binding from all of them, never from the
     *  first walked alone). */
    final Map<String, List<Overload>> overloads = new TreeMap<>();
    /** Qualified key ({@code cls.name/arity:params}) -> the overload's own rows (S0-d side table). The merged
     *  {@link #functions} row keeps every overload's rows, as before; this holds each qualifiable overload's own
     *  calls, accesses and typed-args copies beside it. Get-or-created: a fallback copy may arrive before its
     *  overload's walk. */
    final Map<String, Fn> overloadRows = new TreeMap<>();
    /** Qualified keys two overloads computed (an array against a scalar): neither binds, both stay merged-only. */
    final Set<String> poisonedQualifiers = new java.util.TreeSet<>();
    final Map<String, Object> imports = new TreeMap<>();
    final Map<String, String[]> sources = new TreeMap<>();      // rel -> lines
    final Map<String, List<String>> fileImports = new TreeMap<>(); // rel -> import names (no static, no ".*")
    final Map<String, String> filePackage = new TreeMap<>();
    int resolvedCalls, externalCalls, unresolvedCalls;
    final List<Map<String, Object>> contracts = new ArrayList<>();   // stated thread-safety contracts
    /** {@code <class>.<method>} to its declared return type (qualified in {@link #normalize}); "" when overloads
     *  disagree or the type is void, primitive or an array: no type is guessed. */
    final Map<String, String> returnTypes = new TreeMap<>();

    Model(Path root) {
        this.root = root;
    }

    static final class FieldInfo {
        String name, type = "", init = "";
        final List<String> typeArgs = new ArrayList<>();      // the declared type's arguments, erased, in order
        final List<String> assigned = new ArrayList<>();      // the values assigned to it anywhere in its class
        boolean isFinal, isVolatile, isStatic;
        int line;                                               // where it is declared
    }

    static final class ClassInfo {
        String name, file, kind, module;
        int start, end;
        boolean isPublic, isAbstract, hasConstructor;
        final List<String> bases = new ArrayList<>();
        final java.util.Set<String> libAncestors = new java.util.TreeSet<>();   // library supertypes of library bases
        final Map<String, FieldInfo> fields = new TreeMap<>();
        final java.util.Set<String> methods = new java.util.TreeSet<>();         // declared method names (pass 1)
        TypeDeclaration<?> node;
    }

    /** A function: a method, a constructor ({@code <init>}), a static initialiser ({@code <clinit>}), or a
     *  synthetic one (a lambda, a method reference's wrapper, an anonymous class's method). Overloads merge. */
    static final class Fn {
        String q, cls, file, kind, module;
        int start = Integer.MAX_VALUE, end;
        boolean isPublic, isStatic, isSynchronized, returnsNew;
        boolean returnsSelf, publishesSelf, isAbstract;
        final List<String> returnsNewClasses = new ArrayList<>();
        String anonType;                        // the type of an anonymous class's ``new X() {...}``
        final List<Map<String, Object>> calls = new ArrayList<>();
        final List<Map<String, Object>> accesses = new ArrayList<>();
        final List<Map<String, Object>> acquires = new ArrayList<>();
        boolean declaresThrows;                                           // a ``throws`` clause
        final List<Map<String, Object>> throwLines = new ArrayList<>();  // its own ``throw`` rows (line, kind)
        final List<Map<String, Object>> tries = new ArrayList<>();        // try blocks and their handlers
        final List<Map<String, Object>> blocking = new ArrayList<>();     // its own blocking waits
        final List<Map<String, Object>> typedArgs = new ArrayList<>();    // side-table rows only: their typed-args copies
    }

    void declare(String rel, CompilationUnit cu, String text) {
        sources.put(rel, text.split("\n", -1));
        filePackage.put(rel, cu.getPackageDeclaration().map(p -> p.getNameAsString()).orElse(""));
        List<String> ims = new ArrayList<>();
        cu.getImports().forEach(im -> ims.add(im.getNameAsString() + (im.isAsterisk() ? ".*" : "")));
        fileImports.put(rel, ims);
        for (TypeDeclaration<?> t : cu.findAll(TypeDeclaration.class)) {
            if (Model.isLocal(t) || t.getFullyQualifiedName().isEmpty()) continue;
            ClassInfo c = new ClassInfo();
            c.name = t.getFullyQualifiedName().get();
            c.file = rel;
            c.module = moduleOf(rel, cu);
            c.node = t;
            c.kind = t instanceof ClassOrInterfaceDeclaration ci ? (ci.isInterface() ? "interface" : "class")
                    : t instanceof EnumDeclaration ? "enum" : t instanceof RecordDeclaration ? "record" : "type";
            c.start = t.getBegin().map(p -> p.line).orElse(0);
            c.end = t.getEnd().map(p -> p.line).orElse(0);
            c.isPublic = publicChain(t);
            c.isAbstract = t instanceof ClassOrInterfaceDeclaration ci && (ci.isAbstract() || ci.isInterface());
            if (t instanceof ClassOrInterfaceDeclaration ci) {
                for (ClassOrInterfaceType b : ci.getExtendedTypes()) c.bases.add(qualify(b));
                for (ClassOrInterfaceType b : ci.getImplementedTypes()) c.bases.add(qualify(b));
                for (ClassOrInterfaceType b : ci.getExtendedTypes()) libAncestors(b, c.libAncestors);
                for (ClassOrInterfaceType b : ci.getImplementedTypes()) libAncestors(b, c.libAncestors);
            } else if (t instanceof EnumDeclaration en) {
                for (ClassOrInterfaceType b : en.getImplementedTypes()) c.bases.add(qualify(b));
            } else if (t instanceof RecordDeclaration rd) {
                for (ClassOrInterfaceType b : rd.getImplementedTypes()) c.bases.add(qualify(b));
            }
            for (BodyDeclaration<?> m : t.getMembers()) {
                if (m instanceof com.github.javaparser.ast.body.MethodDeclaration md) {
                    Overload o = new Overload();
                    for (com.github.javaparser.ast.body.Parameter p : md.getParameters()) {
                        o.params.add(p.getType().asString().replaceAll("<.*", ""));
                        if (p.isVarArgs()) o.varargs = true;
                    }
                    overloads.computeIfAbsent(c.name + "." + md.getNameAsString(), k -> new ArrayList<>()).add(o);
                    c.methods.add(md.getNameAsString());
                    String rt = md.getType().isClassOrInterfaceType()
                            ? md.getType().asClassOrInterfaceType().getNameWithScope().replaceAll("<.*", "") : "";
                    String key = c.name + "." + md.getNameAsString();
                    String had = returnTypes.get(key);
                    returnTypes.put(key, had == null || had.equals(rt) ? rt : "");
                    collectContracts(rel, ims, key, "method", md.getAnnotations());
                }
                if (m instanceof FieldDeclaration fd) {
                    for (VariableDeclarator v : fd.getVariables()) {
                        FieldInfo fi = new FieldInfo();
                        fi.name = v.getNameAsString();
                        fi.line = v.getBegin().map(pos -> pos.line).orElse(0);
                        fi.type = typeName(v);
                        fi.typeArgs.addAll(typeArgs(v.getType()));
                        fi.init = v.getInitializer().map(Node::toString).orElse("");
                        fi.isFinal = fd.isFinal() || (c.kind.equals("interface"));
                        fi.isStatic = fd.isStatic() || (c.kind.equals("interface"));
                        fi.isVolatile = fd.hasModifier(Modifier.Keyword.VOLATILE);
                        c.fields.put(fi.name, fi);
                        collectContracts(rel, ims, c.name + "." + fi.name, "field", fd.getAnnotations());
                    }
                }
            }
            collectContracts(rel, ims, c.name, "class", t.getAnnotations());
            // what the class assigns to its own fields (``this.f = new ConcurrentHashMap<>()`` in a constructor)
            for (com.github.javaparser.ast.expr.AssignExpr a : t.findAll(com.github.javaparser.ast.expr.AssignExpr.class)) {
                String target = a.getTarget() instanceof com.github.javaparser.ast.expr.FieldAccessExpr fa
                        && fa.getScope() instanceof com.github.javaparser.ast.expr.ThisExpr ? fa.getNameAsString()
                        : a.getTarget() instanceof com.github.javaparser.ast.expr.NameExpr n ? n.getNameAsString() : null;
                FieldInfo fi = target == null ? null : c.fields.get(target);
                if (fi != null && a.getOperator() == com.github.javaparser.ast.expr.AssignExpr.Operator.ASSIGN) {
                    String v = a.getValue().toString();
                    fi.assigned.add(v.length() > 200 ? v.substring(0, 200) : v);
                }
            }
            c.hasConstructor = !t.getConstructors().isEmpty();
            if (t instanceof RecordDeclaration rd) {
                rd.getParameters().forEach(p -> {
                    FieldInfo fi = new FieldInfo();
                    fi.name = p.getNameAsString();
                    fi.line = p.getBegin().map(pos -> pos.line).orElse(0);
                    fi.isFinal = true;
                    fi.typeArgs.addAll(typeArgs(p.getType()));
                    c.fields.put(fi.name, fi);
                });
            }
            classes.put(c.name, c);
        }
    }

    /** Stated thread-safety contracts. JCIP annotations (and their
     *  {@code javax.annotation.concurrent} twins, same simple names): matched by
     *  fully-qualified use, or by simple name when the file imports the
     *  package (single-type or on-demand). A same-named user annotation with
     *  no such import is not a contract. Deterministic: callers walk AST
     *  order; {@link #contractRows} sorts by (target, kind). */
    static final Set<String> JCIP_PACKAGES = Set.of("net.jcip.annotations", "javax.annotation.concurrent");
    static final Set<String> JCIP = Set.of("ThreadSafe", "Immutable", "NotThreadSafe", "GuardedBy");

    static String contractKind(String name, List<String> imports) {
        int dot = name.lastIndexOf('.');
        String simple = dot >= 0 ? name.substring(dot + 1) : name;
        if (!JCIP.contains(simple)) return null;
        for (String pkg : JCIP_PACKAGES) {
            if (dot < 0) {
                if (imports.contains(pkg + "." + simple) || imports.contains(pkg + ".*")) return simple;
            } else if (name.equals(pkg + "." + simple)) {
                return simple;
            } else if ((pkg + "." + simple).endsWith("." + name)
                    && imports.stream().anyMatch(im -> im.equals(pkg) || im.startsWith(pkg + "."))) {
                return simple;
            }
        }
        return null;
    }

    void collectContracts(String rel, List<String> imports, String target, String on,
            List<AnnotationExpr> anns) {
        for (AnnotationExpr a : anns) {
            String kind = contractKind(a.getNameAsString(), imports);
            if (kind == null) continue;
            String value = "";
            if (a instanceof SingleMemberAnnotationExpr s) {
                value = s.getMemberValue().toString();
            } else if (a instanceof NormalAnnotationExpr n) {
                value = n.getPairs().stream().filter(p -> p.getNameAsString().equals("value")).findFirst()
                        .map(p -> p.getValue().toString()).orElse("");
            }
            Map<String, Object> r = new LinkedHashMap<>();
            r.put("target", target);
            r.put("on", on);
            r.put("kind", kind);
            r.put("value", value);
            r.put("file", rel);
            r.put("line", a.getBegin().map(p -> p.line).orElse(0));
            contracts.add(r);
        }
    }

    List<Map<String, Object>> contractRows() {
        contracts.sort((a, b) -> {
            int c = ((String) a.get("target")).compareTo((String) b.get("target"));
            if (c != 0) return c;
            c = ((String) a.get("kind")).compareTo((String) b.get("kind"));
            if (c != 0) return c;
            return Integer.compare((Integer) a.get("line"), (Integer) b.get("line"));
        });
        return contracts;
    }

    static boolean isLocal(TypeDeclaration<?> t) {
        return t.getParentNode().filter(p -> p instanceof com.github.javaparser.ast.stmt.LocalClassDeclarationStmt
                || p instanceof com.github.javaparser.ast.stmt.LocalRecordDeclarationStmt).isPresent();
    }

    static String moduleOf(String rel, CompilationUnit cu) {
        String pkg = cu.getPackageDeclaration().map(p -> p.getNameAsString()).orElse("");
        String base = rel.substring(rel.lastIndexOf('/') + 1);
        if (base.endsWith(".java")) base = base.substring(0, base.length() - 5);
        return pkg.isEmpty() ? base : pkg + "." + base;
    }

    static boolean publicChain(Node n) {
        Node cur = n;
        while (cur != null) {
            if (cur instanceof TypeDeclaration<?> t) {
                boolean iface = t instanceof ClassOrInterfaceDeclaration ci && ci.isInterface();
                boolean parentIface = t.getParentNode().filter(p -> p instanceof ClassOrInterfaceDeclaration pc
                        && pc.isInterface()).isPresent();
                if (!t.isPublic() && !parentIface && !(iface && t.isNestedType() && parentIface)) return false;
            }
            cur = cur.getParentNode().orElse(null);
        }
        return true;
    }

    static String qualify(ClassOrInterfaceType t) {
        try {
            return t.resolve().describe().replaceAll("<.*", "");
        } catch (Exception | StackOverflowError e) {
            return t.getNameWithScope();
        }
    }

    /** The library supertypes of a base (``BlockingDeque`` gives ``java.util.Deque``, ``java.util.Queue`` ...), by the
     *  reflection solver; nothing when it cannot resolve the base or the base is a project type. */
    static void libAncestors(ClassOrInterfaceType b, java.util.Set<String> out) {
        try {
            var rt = b.resolve().asReferenceType();
            if (rt.getTypeDeclaration().map(d -> d.getClass().getName().contains("Reflection")).orElse(false)) {
                for (var a : rt.getAllAncestors()) out.add(a.getQualifiedName());
            }
        } catch (Exception | StackOverflowError e) {
            // unresolved: none
        }
    }

    static String typeName(VariableDeclarator v) {
        try {
            var rt = v.getType().resolve();
            if (rt.isReferenceType()) return rt.asReferenceType().getQualifiedName();
            return rt.describe();
        } catch (Exception | StackOverflowError e) {
            return v.getType().asString().replaceAll("<.*", "");
        }
    }

    /** The type arguments of a declared type ({@code Map<String, List<Seat>>} gives {@code java.lang.String} and
     *  {@code java.util.List}), each erased: resolved by the solver, else its name as written (a wildcard as written);
     *  nothing for a raw or non-generic type. */
    static List<String> typeArgs(com.github.javaparser.ast.type.Type t) {
        List<String> out = new ArrayList<>();
        if (!(t instanceof ClassOrInterfaceType ct) || ct.getTypeArguments().isEmpty()) return out;
        for (com.github.javaparser.ast.type.Type a : ct.getTypeArguments().get()) {
            if (a instanceof ClassOrInterfaceType at) {
                String q;
                try {
                    var rt = at.resolve();
                    q = rt.isReferenceType() ? rt.asReferenceType().getQualifiedName() : at.getNameWithScope();
                } catch (Exception | StackOverflowError e) {
                    q = at.getNameWithScope();
                }
                out.add(q);
            } else {
                out.add(a.asString());
            }
        }
        return out;
    }

    /** After pass 1: base classes and field types the solver left as simple names, mapped to project classes. */
    void normalize() {
        for (Map.Entry<String, String> e : returnTypes.entrySet()) {
            String cls = e.getKey().substring(0, e.getKey().lastIndexOf('.'));
            ClassInfo ci = classes.get(cls);
            if (ci != null && !e.getValue().isEmpty()) e.setValue(qualifyName(e.getValue(), ci.file, ci.name));
        }
        for (ClassInfo c : classes.values()) {
            for (int i = 0; i < c.bases.size(); i++) c.bases.set(i, qualifyName(c.bases.get(i), c.file, c.name));
            for (FieldInfo f : c.fields.values()) {
                if (!f.type.isEmpty()) f.type = qualifyName(f.type, c.file, c.name);
                for (int i = 0; i < f.typeArgs.size(); i++) {          // a wildcard or array stays as written
                    String a = f.typeArgs.get(i);
                    if (a.matches("[\\w.$]+")) f.typeArgs.set(i, qualifyName(a, c.file, c.name));
                }
            }
        }
    }

    private static final Set<String> JAVA_LANG = Set.of("Runnable", "Thread", "Object", "Comparable", "Iterable",
            "AutoCloseable", "Cloneable", "Exception", "RuntimeException", "Error", "Throwable", "Number", "String",
            "Integer", "Long", "Boolean", "Enum", "Record", "ThreadLocal", "InheritableThreadLocal", "Runtime");

    /** A type name as written (generics stripped) to a project class's qualified name when one fits: itself, a
     *  nested class of the using class or its outers, the same package, an import, or the one project class of
     *  that simple name; else the name an import or java.lang gives it; else the name unchanged. */
    String qualifyName(String name, String file, String using) {
        if (name == null || name.isEmpty()) return name;
        String n = name.replaceAll("<.*", "").replace("[]", "").trim();
        if (classes.containsKey(n)) return n;
        for (String k = using; k != null; k = k.contains(".") ? k.substring(0, k.lastIndexOf('.')) : null) {
            if (classes.containsKey(k + "." + n)) return k + "." + n;
        }
        String pkg = filePackage.getOrDefault(file, "");
        if (classes.containsKey(pkg.isEmpty() ? n : pkg + "." + n)) return pkg.isEmpty() ? n : pkg + "." + n;
        String first = n.contains(".") ? n.substring(0, n.indexOf('.')) : n;
        String rest = n.contains(".") ? n.substring(n.indexOf('.')) : "";
        for (String im : fileImports.getOrDefault(file, List.of())) {
            if (im.endsWith("." + first)) return im + rest;
            if (im.endsWith(".*") && classes.containsKey(im.substring(0, im.length() - 1) + n)) {
                return im.substring(0, im.length() - 1) + n;
            }
        }
        String hit = null;
        for (String k : classes.keySet()) {
            if (k.endsWith("." + n)) {
                if (hit != null) return n;          // ambiguous
                hit = k;
            }
        }
        if (hit != null) return hit;
        if (!n.contains(".") && JAVA_LANG.contains(n)) return "java.lang." + n;
        return n;
    }

    Fn fn(String q, String cls, String file, String kind, String module) {
        Fn f = functions.get(q);
        if (f == null) {
            f = new Fn();
            f.q = q;
            f.cls = cls;
            f.file = file;
            f.kind = kind;
            f.module = module;
            functions.put(q, f);
        }
        return f;
    }

    /** The side-table row for one overload's walk (its span adopting a copy-pre-created row), or null when the key
     *  is poisoned or a second span claims it — then the row is dropped and the overloads stay merged-only. */
    Fn overload(String q, String cls, String file, String kind, String module, int start, int end) {
        if (poisonedQualifiers.contains(q)) return null;
        Fn f = overloadRows.get(q);
        if (f == null) {
            f = new Fn();
            f.q = q;
            f.cls = cls;
            f.file = file;
            f.kind = kind;
            f.module = module;
            f.start = start;
            f.end = end;
            overloadRows.put(q, f);
            return f;
        }
        if (f.start == Integer.MAX_VALUE) {   // a copy arrived before the walk: the walk adopts the row
            f.cls = cls;
            f.file = file;
            f.kind = kind;
            f.module = module;
            f.start = start;
            f.end = end;
            return f;
        }
        if (f.start == start && f.end == end) return f;
        overloadRows.remove(q);
        poisonedQualifiers.add(q);
        return null;
    }

    /** A side-table row for a copy to land on, pre-created when its overload's walk has not arrived yet; null
     *  when the key is poisoned. */
    Fn overloadForCopy(String q, String cls, String file) {
        if (poisonedQualifiers.contains(q)) return null;
        Fn f = overloadRows.get(q);
        if (f == null) {
            f = new Fn();
            f.q = q;
            f.cls = cls;
            f.file = file;
            f.kind = "method";
            overloadRows.put(q, f);
        }
        return f;
    }

    /** After pass 2: a call's qualified bind names an emitted side-table row, or it is null (merged-only). */
    void sealQualified() {
        for (Fn f : functions.values()) {
            for (Map<String, Object> c : f.calls) {
                Object q = c.get("qtarget");
                if (q instanceof String s && !overloadRows.containsKey(s)) c.put("qtarget", null);
            }
        }
    }

    String digest(String file, int start, int end) {
        String[] lines = sources.get(file);
        StringBuilder sb = new StringBuilder();
        if (lines != null) {
            for (int i = Math.max(1, start); i <= Math.min(end, lines.length); i++) sb.append(lines[i - 1]).append('\n');
        }
        try {
            byte[] h = MessageDigest.getInstance("SHA-256").digest(sb.toString().getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(h).substring(0, 16);
        } catch (Exception e) {
            return "";
        }
    }

    List<Map<String, Object>> classRows() {
        List<Map<String, Object>> out = new ArrayList<>();
        for (ClassInfo c : classes.values()) {
            Map<String, Object> r = new LinkedHashMap<>();
            r.put("name", c.name);
            r.put("file", c.file);
            r.put("module", c.module);
            r.put("kind", c.kind);
            r.put("start", c.start);
            r.put("end", c.end);
            r.put("public", c.isPublic);
            r.put("abstract", c.isAbstract);
            r.put("bases", c.bases);
            r.put("lib_ancestors", new ArrayList<>(c.libAncestors));
            r.put("digest", digest(c.file, c.start, c.end));
            List<Map<String, Object>> fs = new ArrayList<>();
            for (FieldInfo f : c.fields.values()) {
                Map<String, Object> fr = new LinkedHashMap<>();
                fr.put("name", f.name);
                fr.put("type", f.type);
                fr.put("type_args", f.typeArgs);
                fr.put("final", f.isFinal);
                fr.put("volatile", f.isVolatile);
                fr.put("line", f.line);
                fr.put("static", f.isStatic);
                fr.put("init", f.init.length() > 200 ? f.init.substring(0, 200) : f.init);
                fr.put("assigned", f.assigned);
                fs.add(fr);
            }
            r.put("fields", fs);
            out.add(r);
        }
        return out;
    }

    List<Map<String, Object>> functionRows() {
        List<Map<String, Object>> out = new ArrayList<>();
        for (Fn f : functions.values()) {
            Map<String, Object> r = new LinkedHashMap<>();
            r.put("q", f.q);
            r.put("class", f.cls);
            r.put("file", f.file);
            r.put("module", f.module);
            r.put("kind", f.kind);
            r.put("start", f.start == Integer.MAX_VALUE ? 0 : f.start);
            r.put("end", f.end);
            r.put("public", f.isPublic);
            r.put("static", f.isStatic);
            r.put("synchronized", f.isSynchronized);
            r.put("returns_new", f.returnsNew);
            r.put("returns_self", f.returnsSelf);
            r.put("returns_new_classes", new ArrayList<>(new java.util.TreeSet<>(f.returnsNewClasses)));
            r.put("abstract", f.isAbstract);
            r.put("publishes_self", f.publishesSelf);
            r.put("anon_type", f.anonType);
            r.put("digest", digest(f.file, f.start, f.end));
            r.put("calls", f.calls);
            r.put("accesses", f.accesses);
            r.put("acquires", f.acquires);
            r.put("throws", f.declaresThrows);
            r.put("throw_lines", f.throwLines);
            r.put("tries", f.tries);
            r.put("blocking", f.blocking);
            out.add(r);
        }
        return out;
    }

    List<Map<String, Object>> overloadRows() {
        List<Map<String, Object>> out = new ArrayList<>();
        for (Fn f : overloadRows.values()) {
            if (f.start == Integer.MAX_VALUE) continue;   // a copy with no walk: not an overload's own rows
            Map<String, Object> r = new LinkedHashMap<>();
            r.put("q", f.q);
            r.put("class", f.cls);
            r.put("file", f.file);
            r.put("module", f.module);
            r.put("kind", f.kind);
            r.put("start", f.start);
            r.put("end", f.end);
            r.put("calls", f.calls);
            r.put("accesses", f.accesses);
            r.put("typed_args", f.typedArgs);
            out.add(r);
        }
        return out;
    }
}
