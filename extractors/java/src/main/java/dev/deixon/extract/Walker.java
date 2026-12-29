package dev.deixon.extract;

import com.github.javaparser.ast.CompilationUnit;
import com.github.javaparser.ast.Node;
import com.github.javaparser.ast.body.BodyDeclaration;
import com.github.javaparser.ast.body.ClassOrInterfaceDeclaration;
import com.github.javaparser.ast.body.ConstructorDeclaration;
import com.github.javaparser.ast.body.EnumConstantDeclaration;
import com.github.javaparser.ast.body.EnumDeclaration;
import com.github.javaparser.ast.body.FieldDeclaration;
import com.github.javaparser.ast.body.InitializerDeclaration;
import com.github.javaparser.ast.body.MethodDeclaration;
import com.github.javaparser.ast.body.Parameter;
import com.github.javaparser.ast.body.TypeDeclaration;
import com.github.javaparser.ast.body.VariableDeclarator;
import com.github.javaparser.ast.expr.ArrayAccessExpr;
import com.github.javaparser.ast.expr.AssignExpr;
import com.github.javaparser.ast.expr.ClassExpr;
import com.github.javaparser.ast.expr.Expression;
import com.github.javaparser.ast.expr.FieldAccessExpr;
import com.github.javaparser.ast.expr.LambdaExpr;
import com.github.javaparser.ast.expr.MethodCallExpr;
import com.github.javaparser.ast.expr.MethodReferenceExpr;
import com.github.javaparser.ast.expr.NameExpr;
import com.github.javaparser.ast.expr.ObjectCreationExpr;
import com.github.javaparser.ast.expr.SuperExpr;
import com.github.javaparser.ast.expr.ThisExpr;
import com.github.javaparser.ast.expr.UnaryExpr;
import com.github.javaparser.ast.stmt.BlockStmt;
import com.github.javaparser.ast.stmt.CatchClause;
import com.github.javaparser.ast.stmt.DoStmt;
import com.github.javaparser.ast.stmt.ExplicitConstructorInvocationStmt;
import com.github.javaparser.ast.stmt.ExpressionStmt;
import com.github.javaparser.ast.stmt.ForEachStmt;
import com.github.javaparser.ast.stmt.ForStmt;
import com.github.javaparser.ast.stmt.IfStmt;
import com.github.javaparser.ast.stmt.LabeledStmt;
import com.github.javaparser.ast.stmt.LocalClassDeclarationStmt;
import com.github.javaparser.ast.stmt.LocalRecordDeclarationStmt;
import com.github.javaparser.ast.stmt.Statement;
import com.github.javaparser.ast.stmt.SwitchEntry;
import com.github.javaparser.ast.stmt.SwitchStmt;
import com.github.javaparser.ast.stmt.SynchronizedStmt;
import com.github.javaparser.ast.stmt.TryStmt;
import com.github.javaparser.ast.stmt.WhileStmt;
import com.github.javaparser.resolution.declarations.ResolvedMethodDeclaration;
import com.github.javaparser.resolution.declarations.ResolvedValueDeclaration;
import com.github.javaparser.resolution.types.ResolvedReferenceType;
import com.github.javaparser.resolution.types.ResolvedType;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.function.Supplier;

/** Pass 2 over one compilation unit: functions, accesses with the locks held, calls, lock acquisitions, starts,
 *  blocking waits. */
final class Walker {
    private static final int READ = 0, WRITE = 1, RW = 2;
    private static final Set<String> WRITE_OPS = Set.of("add", "addAll", "addFirst", "addLast", "put", "putAll",
            "putIfAbsent", "remove", "removeAll", "removeIf", "retainAll", "clear", "set", "offer", "offerFirst",
            "offerLast", "poll", "pollFirst", "pollLast", "push", "pop", "removeFirst", "removeLast", "compute",
            "computeIfAbsent", "computeIfPresent", "merge", "replace", "replaceAll", "sort", "incrementAndGet",
            "decrementAndGet", "getAndIncrement", "getAndDecrement", "addAndGet", "getAndAdd", "getAndSet",
            "compareAndSet", "weakCompareAndSet", "lazySet", "accumulateAndGet", "updateAndGet", "getAndUpdate",
            "getAndAccumulate", "take", "drainTo", "transfer", "increment", "decrement", "reset");
    /** Container reads that hand back an element, which a write through it changes. */
    private static final Set<String> ELEMENT_OPS = Set.of("get", "getOrDefault", "peek", "peekFirst", "peekLast",
            "element", "first", "last", "firstEntry", "lastEntry");
    private static final Set<String> ITER_OPS = Set.of("iterator", "listIterator", "stream", "parallelStream",
            "forEach", "spliterator");
    private static final Set<String> READ_OPS = Set.of("get", "getOrDefault", "contains", "containsKey",
            "containsValue", "containsAll", "size", "isEmpty", "keySet", "values", "entrySet", "peek", "peekFirst",
            "peekLast", "element", "indexOf", "lastIndexOf", "first", "last", "firstKey", "lastKey", "toArray",
            "subList", "intValue", "longValue", "getPlain", "getAcquire", "sum", "headMap", "tailMap",
            "ceilingKey", "floorKey", "higherKey", "lowerKey");
    private static final Set<String> COLLECTIONS = Set.of("ArrayList", "LinkedList", "List", "Collection", "Set",
            "HashSet", "LinkedHashSet", "TreeSet", "SortedSet", "NavigableSet", "Map", "HashMap", "LinkedHashMap",
            "TreeMap", "SortedMap", "NavigableMap", "Deque", "ArrayDeque", "Queue", "PriorityQueue", "EnumMap",
            "EnumSet", "IdentityHashMap", "WeakHashMap", "BitSet", "Vector", "Hashtable", "Stack", "Iterable");
    private static final Set<String> SYNC_UTIL = Set.of("Vector", "Hashtable", "Stack");
    private static final Set<String> EXECUTOR_OPS = Set.of("submit", "execute", "invokeAll", "invokeAny",
            "schedule", "scheduleAtFixedRate", "scheduleWithFixedDelay");
    /** Blocking waits, by declaring type: a call of one of these methods on a receiver of the type, or a subtype
     *  of it, is a wait the async-transport obligation reads. JDK-only in v0. Starts and waits are different
     *  questions, so this sits beside EXECUTOR_OPS, not inside it. */
    private static final Map<String, Set<String>> BLOCKING_OPS = Map.ofEntries(
            Map.entry("java.util.concurrent.Future", Set.of("get", "join")),
            Map.entry("java.util.concurrent.CountDownLatch", Set.of("await")),
            Map.entry("java.util.concurrent.CyclicBarrier", Set.of("await")),
            Map.entry("java.util.concurrent.locks.Condition",
                    Set.of("await", "awaitUninterruptibly", "awaitNanos", "awaitUntil")),
            Map.entry("java.util.concurrent.Semaphore", Set.of("acquire", "acquireUninterruptibly", "tryAcquire")),
            Map.entry("java.util.concurrent.Phaser",
                    Set.of("arriveAndAwaitAdvance", "awaitAdvance", "awaitAdvanceInterruptibly")),
            Map.entry("java.util.concurrent.Exchanger", Set.of("exchange")),
            Map.entry("java.util.concurrent.locks.LockSupport", Set.of("park", "parkNanos", "parkUntil")),
            Map.entry("java.lang.Thread", Set.of("join", "sleep")),
            Map.entry("java.lang.Object", Set.of("wait")),
            Map.entry("java.util.concurrent.BlockingQueue", Set.of("take", "put")),
            Map.entry("java.util.concurrent.ExecutorService", Set.of("awaitTermination")));
    /** Wait verbs for the name fallback: a call of one of these on a receiver that does not resolve is a wait
     *  with confidence "name", in the Python precedent's direction. FROZEN for v0. */
    private static final Set<String> WAIT_VERBS = Set.of("get", "join", "await", "sleep", "wait", "take",
            "lockInterruptibly");

    private final Model m;
    private final String file;
    private final CompilationUnit cu;
    private final String module;
    private int synth;

    Walker(Model m, String file, CompilationUnit cu) {
        this.m = m;
        this.file = file;
        this.cu = cu;
        this.module = Model.moduleOf(file, cu);
    }

    /** The state a function's walk needs: the function, its class, whether it constructs, its local names. */
    private static final class Ctx {
        Model.Fn fn;
        String cls;
        boolean ctor, clinit, startArg;
        String storing;                         // how the value an assignment stores is made
        String overload;                        // the side-table key this walk's rows land on, null when merged-only
        boolean ownBody = true;                 // false inside a nested lambda or class: its rows are its own rows
        Set<String> locals = new HashSet<>();
        final Map<String, Map<String, Object>> pendingLocks = new java.util.HashMap<>();   // lock() awaiting its unlock()
    }

    /** {@code guardBy} is the lock key of the receiver's own monitor ({@code synchronized (R)}) and {@code guard}
     *  the key the receiver's class gives its own monitor; both null when the receiver is not a stable local or final
     *  field. */
    private record FieldRef(String key, String decl, Model.FieldInfo info, Object recv, String guardBy, String guard) {
        FieldRef(String key, String decl, Model.FieldInfo info, Object recv) {
            this(key, decl, info, recv, null, null);
        }
    }

    private static <T> T safe(Supplier<T> s) {
        try {
            return s.get();
        } catch (Exception | StackOverflowError | NoClassDefFoundError e) {
            return null;
        }
    }

    void run() {
        for (TypeDeclaration<?> t : cu.findAll(TypeDeclaration.class)) {
            if (Model.isLocal(t) || t.getFullyQualifiedName().isEmpty()) continue;
            walkType(t, t.getFullyQualifiedName().get());
        }
    }

    private void walkType(TypeDeclaration<?> t, String cls) {
        Model.ClassInfo ci = m.classes.get(cls);
        boolean iface = t instanceof ClassOrInterfaceDeclaration c && c.isInterface();
        for (BodyDeclaration<?> b : t.getMembers()) {
            if (b instanceof MethodDeclaration md) {
                Ctx c = ctx(cls, cls + "." + md.getNameAsString(), "method", md, false, false);
                c.overload = claimOverload(cls, md.getNameAsString(), md.getParameters(), md, "method");
                c.fn.isPublic |= (md.isPublic() || (iface && !md.isPrivate())) && ci != null && ci.isPublic;
                c.fn.isStatic = md.isStatic();
                c.fn.declaresThrows = !md.getThrownExceptions().isEmpty();
                Set<String> held = new TreeSet<>();
                if (md.isSynchronized()) {
                    c.fn.isSynchronized = true;
                    String k = monitor(cls, md.isStatic());
                    held.add(k);
                    Map<String, Object> ar = acquire(c, k, line(md), endLine(md));
                    ar.put("on", md.isStatic() ? cls + ".class" : "this");
                    ar.put("type", cls);
                }
                md.getParameters().forEach(p -> c.locals.add(p.getNameAsString()));
                collectLocals(md, c.locals);
                md.getBody().ifPresent(body -> walkStmt(body, c, held));
                c.fn.returnsNew = returnsNew(md, cls, c.fn.returnsNewClasses);
                c.fn.returnsSelf = returnsSelf(md);
                c.fn.isAbstract = md.getBody().isEmpty();
                c.fn.publishesSelf = publishesSelf(md);
            } else if (b instanceof ConstructorDeclaration cd) {
                Ctx c = ctx(cls, cls + ".<init>", "constructor", cd, true, false);
                c.overload = claimOverload(cls, "<init>", cd.getParameters(), cd, "constructor");
                c.fn.isPublic |= cd.isPublic() && ci != null && ci.isPublic;
                c.fn.declaresThrows = !cd.getThrownExceptions().isEmpty();
                cd.getParameters().forEach(p -> c.locals.add(p.getNameAsString()));
                collectLocals(cd, c.locals);
                walkStmt(cd.getBody(), c, new TreeSet<>());
            } else if (b instanceof InitializerDeclaration id) {
                Ctx c = ctx(cls, cls + (id.isStatic() ? ".<clinit>" : ".<init>"),
                        id.isStatic() ? "initializer" : "constructor", id, !id.isStatic(), id.isStatic());
                collectLocals(id, c.locals);
                walkStmt(id.getBody(), c, new TreeSet<>());
            } else if (b instanceof FieldDeclaration fd) {
                for (VariableDeclarator v : fd.getVariables()) {
                    if (v.getInitializer().isEmpty()) continue;
                    boolean st = fd.isStatic() || iface;
                    Ctx c = ctx(cls, cls + (st ? ".<clinit>" : ".<init>"), st ? "initializer" : "constructor", v,
                            !st, st);
                    if (!st && ci != null && ci.isPublic && !ci.hasConstructor) c.fn.isPublic = true;   // the default one
                    walkExpr(v.getInitializer().get(), c, new TreeSet<>(), READ);
                    Model.FieldInfo fi = ci == null ? null : ci.fields.get(v.getNameAsString());
                    c.storing = valueKind(v.getInitializer().get(), c);
                    if (fi != null) access(c, new FieldRef(cls + "." + fi.name, cls, fi, st ? "?" : "self"),
                            "write", line(v), "attribute", new TreeSet<>(), false);
                    c.storing = null;
                }
            }
        }
        if (t instanceof EnumDeclaration en) {
            for (EnumConstantDeclaration ec : en.getEntries()) {
                Ctx c = ctx(cls, cls + ".<clinit>", "initializer", ec, false, true);
                ec.getArguments().forEach(a -> walkExpr(a, c, new TreeSet<>(), READ));
            }
        }
    }

    /** Every {@code return} of the method (not of a lambda or class inside it) is a {@code new} of a project
     *  class, and there is one. */
    private boolean returnsNew(MethodDeclaration md, String cls, List<String> classes) {
        List<com.github.javaparser.ast.stmt.ReturnStmt> rs = new ArrayList<>();
        for (com.github.javaparser.ast.stmt.ReturnStmt r : md.findAll(com.github.javaparser.ast.stmt.ReturnStmt.class)) {
            Node p = r.getParentNode().orElse(null);
            while (p != null && p != md && !(p instanceof LambdaExpr) && !(p instanceof ObjectCreationExpr)) {
                p = p.getParentNode().orElse(null);
            }
            if (p == md) rs.add(r);
        }
        if (rs.isEmpty()) return false;
        int news = 0;
        for (com.github.javaparser.ast.stmt.ReturnStmt r : rs) {
            List<Expression> branches = new ArrayList<>();
            branchesOf(r.getExpression().orElse(null), branches);
            for (Expression e : branches) {
                if (e instanceof com.github.javaparser.ast.expr.NullLiteralExpr) continue;   // no object
                if (!(e instanceof ObjectCreationExpr oc) || oc.getAnonymousClassBody().isPresent()) return false;
                String t = Model.qualify(oc.getType());
                if (!m.classes.containsKey(t)) t = m.qualifyName(oc.getType().getNameWithScope(), file, cls);
                if (!m.classes.containsKey(t)) return false;
                classes.add(t);
                news++;
            }
        }
        return news > 0;
    }

    /** The method's own returns (not a lambda's or a nested class's) are all {@code this} or a {@code new} of an
     *  anonymous class (which captures {@code this}), and there is one. */
    private static boolean returnsSelf(MethodDeclaration md) {
        int n = 0;
        for (com.github.javaparser.ast.stmt.ReturnStmt r : md.findAll(com.github.javaparser.ast.stmt.ReturnStmt.class)) {
            Node p = r.getParentNode().orElse(null);
            while (p != null && p != md && !(p instanceof LambdaExpr) && !(p instanceof ObjectCreationExpr)) {
                p = p.getParentNode().orElse(null);
            }
            if (p != md) continue;
            List<Expression> branches = new ArrayList<>();
            branchesOf(r.getExpression().orElse(null), branches);
            for (Expression e : branches) {
                if (!(e instanceof ThisExpr) && !(e instanceof ObjectCreationExpr oc && oc.getAnonymousClassBody().isPresent())) {
                    return false;
                }
                n++;
            }
        }
        return n > 0;
    }

    /** The method hands its object on: {@code this} (or {@code C.this}), or an anonymous class or lambda made in
     *  it, is an argument of a call or of an object creation, an assigned value, an initialiser or an array element. */
    private static boolean publishesSelf(MethodDeclaration md) {
        for (ThisExpr t : md.findAll(ThisExpr.class)) {
            if (t.getTypeName().isEmpty() && insideAnon(t, md)) continue;     // the anonymous object's own this
            if (handedOn(t)) return true;
        }
        for (ObjectCreationExpr oc : md.findAll(ObjectCreationExpr.class)) {
            if (oc.getAnonymousClassBody().isPresent() && handedOn(oc)) return true;
        }
        for (LambdaExpr le : md.findAll(LambdaExpr.class)) {
            if (handedOn(le)) return true;
        }
        for (MethodReferenceExpr mr : md.findAll(MethodReferenceExpr.class)) {
            if (mr.getScope() instanceof ThisExpr && handedOn(mr)) return true;
        }
        return false;
    }

    private static boolean insideAnon(Node n, Node stop) {
        for (Node p = n.getParentNode().orElse(null); p != null && p != stop; p = p.getParentNode().orElse(null)) {
            if (p instanceof ObjectCreationExpr oc && oc.getAnonymousClassBody().isPresent()) return true;
        }
        return false;
    }

    private static boolean handedOn(Expression e) {
        Node cur = e;
        Node p = e.getParentNode().orElse(null);
        while (p instanceof com.github.javaparser.ast.expr.EnclosedExpr || p instanceof com.github.javaparser.ast.expr.CastExpr) {
            cur = p;
            p = p.getParentNode().orElse(null);
        }
        Node x = cur;
        if (p instanceof MethodCallExpr mc) return mc.getArguments().stream().anyMatch(a -> a == x);
        if (p instanceof ObjectCreationExpr oc) return oc.getArguments().stream().anyMatch(a -> a == x);
        if (p instanceof AssignExpr a) return a.getValue() == x;
        if (p instanceof VariableDeclarator v) return v.getInitializer().filter(i -> i == x).isPresent();
        return p instanceof com.github.javaparser.ast.expr.ArrayInitializerExpr;
    }

    /** The values an expression may evaluate to: the branches of a conditional, unwrapped of parentheses. */
    private static void branchesOf(Expression e, List<Expression> out) {
        while (e instanceof com.github.javaparser.ast.expr.EnclosedExpr en) e = en.getInner();
        if (e instanceof com.github.javaparser.ast.expr.ConditionalExpr ce) {
            branchesOf(ce.getThenExpr(), out);
            branchesOf(ce.getElseExpr(), out);
        } else if (e != null) {
            out.add(e);
        }
    }

    private Ctx ctx(String cls, String q, String kind, Node n, boolean ctor, boolean clinit) {
        Ctx c = new Ctx();
        c.cls = cls;
        c.ctor = ctor;
        c.clinit = clinit;
        c.fn = m.fn(q, cls, file, kind, module);
        c.fn.start = Math.min(c.fn.start, n.getBegin().map(p -> p.line).orElse(0));
        c.fn.end = Math.max(c.fn.end, n.getEnd().map(p -> p.line).orElse(0));
        if (clinit) c.fn.isStatic = true;
        return c;
    }

    private static final Set<String> PRIMITIVES =
            Set.of("boolean", "byte", "char", "short", "int", "long", "float", "double", "void");

    /** The side-table key this overload's walk claims ({@code cls.name/arity:params}), or null when a parameter
     *  type cannot be qualified (merged-only) or a second span claims the key (poisoned, both merged-only). */
    private String claimOverload(String cls, String name, List<Parameter> params, Node n, String kind) {
        List<String> ps = new ArrayList<>();
        for (Parameter p : params) {
            String spelling = p.getType().asString();
            if (p.isVarArgs() && !spelling.endsWith("[]")) spelling += "[]";
            String t = overloadParam(spelling, file, cls);
            if (t == null) return null;
            ps.add(t);
        }
        String q = cls + "." + name + "/" + ps.size() + ":" + String.join(",", ps);
        return m.overload(q, cls, file, kind, module, line(n), endLine(n)) == null ? null : q;
    }

    /** One parameter's key spelling: generics stripped (overloads differ by erasure), arrays kept (a scalar and an
     *  array are different overloads), varargs as the array they are; null when the spelling cannot be qualified
     *  (ambiguous or unknown: it could collide, so the overload stays merged-only). */
    private String overloadParam(String spelling, String inFile, String using) {
        String s = spelling.replaceAll("<.*", "").trim();
        if (s.endsWith("...")) s = s.substring(0, s.length() - 3) + "[]";
        int dims = 0;
        while (s.endsWith("[]")) {
            s = s.substring(0, s.length() - 2);
            dims++;
        }
        if (PRIMITIVES.contains(s)) return s + "[]".repeat(dims);
        if (s.contains(".") && (m.classes.containsKey(s) || s.startsWith("java."))) {
            return s + "[]".repeat(dims);
        }
        String q = m.qualifyName(s, inFile, using);
        if (q.equals(s) && !m.classes.containsKey(q)) return null;
        return q + "[]".repeat(dims);
    }

    private static void collectLocals(Node n, Set<String> out) {
        n.findAll(VariableDeclarator.class).forEach(v -> {
            if (!(v.getParentNode().orElse(null) instanceof FieldDeclaration)) out.add(v.getNameAsString());
        });
        n.findAll(Parameter.class).forEach(p -> out.add(p.getNameAsString()));
        n.findAll(CatchClause.class).forEach(cc -> out.add(cc.getParameter().getNameAsString()));
    }

    private static int line(Node n) {
        return n.getBegin().map(p -> p.line).orElse(0);
    }

    private static String monitor(String cls, boolean isStatic) {
        return "monitor:" + cls + (isStatic ? ".class" : "");
    }

    /** A lock taken at {@code line}, released at {@code end} (its span; 0 when the release is not known). */
    private Map<String, Object> acquire(Ctx c, String key, int line, int end) {
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("lock", key);
        r.put("line", line);
        r.put("end", end);
        c.fn.acquires.add(r);
        return r;
    }

    private static int endLine(Node n) {
        return n.getEnd().map(p -> p.line).orElse(0);
    }

    // -- statements: the locks held flow through in source order -----------------------------------------------
    private Set<String> walkStmt(Statement s, Ctx c, Set<String> held) {
        if (s instanceof BlockStmt b) {
            Set<String> h = held;
            for (Statement x : b.getStatements()) h = walkStmt(x, c, h);
            return h;
        }
        if (s instanceof ExpressionStmt es) {
            Expression e = es.getExpression();
            if (e instanceof MethodCallExpr mc) {
                String k = lockKey(mc, c);
                if (k != null) {
                    String n = mc.getNameAsString();
                    NameExpr base = lockBase(mc, c);                  // pair per receiver (from.lock, to.lock)
                    String pk = base == null ? k : k + "@" + base.getNameAsString();
                    if (n.equals("lock") || n.equals("lockInterruptibly")) {
                        Set<String> h = new TreeSet<>(held);
                        h.add(k);
                        blockingLock(mc, c, line(mc), held);   // the wait, before the lock is held
                        Map<String, Object> ar = acquire(c, k, line(mc), 0);
                        if (base != null) {
                            String bt = localType(base, c);
                            ar.put("on", base.getNameAsString());
                            ar.put("type", bt == null ? null : bt.replaceAll("<.*", "").trim());
                            ar.put("local", true);
                        }
                        c.pendingLocks.put(pk, ar);                         // its end: the matching unlock()
                        return h;
                    }
                    if (n.equals("unlock")) {
                        Set<String> h = new TreeSet<>(held);
                        h.remove(k);
                        Map<String, Object> open = c.pendingLocks.remove(pk);
                        if (open != null) open.put("end", line(mc));
                        return h;
                    }
                }
            }
            walkExpr(e, c, held, READ);
            return held;
        }
        if (s instanceof SynchronizedStmt ss) {
            walkExpr(ss.getExpression(), c, held, READ);
            String k = syncKey(ss.getExpression(), c);
            Map<String, Object> ar = acquire(c, k, line(ss), endLine(ss.getBody()));
            ar.put("on", ss.getExpression().toString());                            // the locked object
            String lt = ss.getExpression() instanceof ClassExpr ? null : typeOf(ss.getExpression(), c);
            ar.put("type", lt == null ? null : lt.replaceAll("<.*", "").trim());
            Set<String> h = new TreeSet<>(held);
            h.add(k);
            walkStmt(ss.getBody(), c, h);
            return held;
        }
        if (s instanceof TryStmt ts) {
            // the try block's span and each handler's (catch bodies, then the finally block)
            Map<String, Object> tr = new LinkedHashMap<>();
            tr.put("line", line(ts.getTryBlock()));
            tr.put("end", endLine(ts.getTryBlock()));
            List<Object> handlers = new ArrayList<>();
            for (CatchClause cc : ts.getCatchClauses()) handlers.add(catchRow(cc, c));
            tr.put("catches", handlers);
            tr.put("finally", ts.getFinallyBlock().map(fb -> List.of(line(fb), endLine(fb))).orElse(null));
            c.fn.tries.add(tr);
            ts.getResources().forEach(r -> walkExpr(r, c, held, READ));
            Set<String> after = walkStmt(ts.getTryBlock(), c, held);
            for (CatchClause cc : ts.getCatchClauses()) walkStmt(cc.getBody(), c, held);
            if (ts.getFinallyBlock().isPresent()) after = walkStmt(ts.getFinallyBlock().get(), c, after);
            return after;
        }
        if (s instanceof IfStmt is) {
            walkExpr(is.getCondition(), c, held, READ);
            Set<String> thenHeld = held;
            if (is.getCondition() instanceof MethodCallExpr mc && mc.getNameAsString().equals("tryLock")) {
                String k = lockKey(mc, c);
                if (k != null) {
                    thenHeld = new TreeSet<>(held);
                    thenHeld.add(k);
                    acquire(c, k, line(mc), endLine(is.getThenStmt()));
                }
            }
            Set<String> t = walkStmt(is.getThenStmt(), c, thenHeld);
            Set<String> e = is.getElseStmt().isPresent() ? walkStmt(is.getElseStmt().get(), c, held) : held;
            Set<String> out = new TreeSet<>(t);
            out.retainAll(e);
            return out;
        }
        if (s instanceof ForEachStmt fe) {
            FieldRef f = fieldOf(fe.getIterable(), c);
            if (f != null) {
                access(c, f, "read", line(fe), "attribute", held, false);
                if (isContainer(f.info())) access(c, f, "read", line(fe), "iter", held, isSyncType(f.info()));
            } else {
                walkExpr(fe.getIterable(), c, held, READ);
            }
            walkStmt(fe.getBody(), c, held);
            return held;
        }
        if (s instanceof ForStmt fs) {
            fs.getInitialization().forEach(x -> walkExpr(x, c, held, READ));
            fs.getCompare().ifPresent(x -> walkExpr(x, c, held, READ));
            fs.getUpdate().forEach(x -> walkExpr(x, c, held, READ));
            walkStmt(fs.getBody(), c, held);
            return held;
        }
        if (s instanceof WhileStmt ws) {
            walkExpr(ws.getCondition(), c, held, READ);
            walkStmt(ws.getBody(), c, held);
            return held;
        }
        if (s instanceof DoStmt ds) {
            walkStmt(ds.getBody(), c, held);
            walkExpr(ds.getCondition(), c, held, READ);
            return held;
        }
        if (s instanceof SwitchStmt sw) {
            walkExpr(sw.getSelector(), c, held, READ);
            for (SwitchEntry en : sw.getEntries()) {
                Set<String> h = held;
                for (Statement x : en.getStatements()) h = walkStmt(x, c, h);
            }
            return held;
        }
        if (s instanceof LabeledStmt ls) return walkStmt(ls.getStatement(), c, held);
        if (s instanceof com.github.javaparser.ast.stmt.ThrowStmt th) {
            c.fn.throwLines.add(throwRow(th, c));
            walkExpr(th.getExpression(), c, held, READ);
            return held;
        }
        if (s instanceof LocalClassDeclarationStmt || s instanceof LocalRecordDeclarationStmt) return held;
        if (s instanceof ExplicitConstructorInvocationStmt ec) {
            ec.getArguments().forEach(a -> walkExpr(a, c, held, READ));
            String target = c.cls;
            if (!ec.isThis()) {
                Model.ClassInfo ci = m.classes.get(c.cls);
                target = ci == null ? null : ci.bases.stream().filter(m.classes::containsKey).findFirst().orElse(null);
            }
            if (target != null) call(c, line(ec), List.of(target + ".<init>"), "proj", ec.isThis() ? "this()" : "super()",
                    held, "self", false);
            return held;
        }
        for (Node ch : s.getChildNodes()) {
            if (ch instanceof Expression x) walkExpr(x, c, held, READ);
            else if (ch instanceof Statement x) walkStmt(x, c, held);
        }
        return held;
    }

    // -- expressions ------------------------------------------------------------------------------------------
    private void walkExpr(Expression e, Ctx c, Set<String> held, int mode) {
        if (e instanceof AssignExpr a) {
            walkExpr(a.getValue(), c, held, READ);
            String saved = c.storing;
            c.storing = a.getOperator() == AssignExpr.Operator.ASSIGN ? valueKind(a.getValue(), c) : "?";
            walkTarget(a.getTarget(), c, held, a.getOperator() == AssignExpr.Operator.ASSIGN ? WRITE : RW);
            c.storing = saved;
        } else if (e instanceof UnaryExpr u) {
            UnaryExpr.Operator op = u.getOperator();
            boolean inc = op == UnaryExpr.Operator.PREFIX_INCREMENT || op == UnaryExpr.Operator.PREFIX_DECREMENT
                    || op == UnaryExpr.Operator.POSTFIX_INCREMENT || op == UnaryExpr.Operator.POSTFIX_DECREMENT;
            walkTarget(u.getExpression(), c, held, inc ? RW : READ);
        } else if (e instanceof NameExpr || e instanceof FieldAccessExpr || e instanceof ArrayAccessExpr) {
            walkTarget(e, c, held, mode);
        } else if (e instanceof MethodCallExpr mc) {
            walkCall(mc, c, held);
        } else if (e instanceof ObjectCreationExpr oc) {
            walkNew(oc, c, held);
        } else if (e instanceof LambdaExpr le) {
            String q = lambda(le, c);
            call(c, line(le), List.of(q), "arg", "lambda", held, "?", true);
        } else if (e instanceof MethodReferenceExpr mr) {
            List<String> ts = methodRef(mr, c);
            if (!ts.isEmpty()) call(c, line(mr), ts, "arg", mr.toString(), held, "?", true);
        } else {
            for (Node ch : e.getChildNodes()) {
                if (ch instanceof Expression x) walkExpr(x, c, held, READ);
                else if (ch instanceof Statement x) walkStmt(x, c, held);
                else if (ch instanceof VariableDeclarator v) v.getInitializer().ifPresent(i -> walkExpr(i, c, held, READ));
            }
        }
    }

    private void walkTarget(Expression t, Ctx c, Set<String> held, int mode) {
        if (t instanceof ArrayAccessExpr aa) {
            walkExpr(aa.getIndex(), c, held, READ);
            FieldRef f = fieldOf(aa.getName(), c);
            if (f != null) {
                access(c, f, "read", line(aa), "attribute", held, false);
                emit(c, f, mode, line(aa), "item", held, false);
            } else {
                walkExpr(aa.getName(), c, held, READ);
            }
            return;
        }
        if (t instanceof FieldAccessExpr fa) {
            Expression sc = fa.getScope();
            if (!(sc instanceof ThisExpr || sc instanceof SuperExpr) && !isTypeName(sc)) walkExpr(sc, c, held, READ);
        }
        if (t instanceof NameExpr || t instanceof FieldAccessExpr) {
            FieldRef f = fieldOf(t, c);
            if (f != null) emit(c, f, mode, line(t), "attribute", held, false);
            return;
        }
        walkExpr(t, c, held, READ);
    }

    private void emit(Ctx c, FieldRef f, int mode, int line, String via, Set<String> held, boolean sync) {
        if (mode == READ || mode == RW) access(c, f, "read", line, via, held, sync);
        if (mode == WRITE || mode == RW) access(c, f, "write", line, via, held, sync);
    }

    private boolean isTypeName(Expression e) {
        if (!(e instanceof NameExpr n)) return e instanceof FieldAccessExpr fa && fa.toString().chars().allMatch(
                ch -> Character.isJavaIdentifierPart(ch) || ch == '.') && Character.isUpperCase(fa.getNameAsString().charAt(0))
                && safe(() -> fa.calculateResolvedType()) == null;
        String s = n.getNameAsString();
        return !s.isEmpty() && Character.isUpperCase(s.charAt(0)) && safe(() -> n.resolve()) == null;
    }

    private void walkCall(MethodCallExpr mc, Ctx c, Set<String> held) {
        String name = mc.getNameAsString();
        Expression scope = mc.getScope().orElse(null);
        int ln = line(mc);
        // a start: an executor's submit/execute/schedule, CompletableFuture.*Async, Timer.schedule
        String start = startKind(mc, c);
        if (start != null) {
            if (scope != null) walkExpr(scope, c, held, READ);
            List<String> targets = new ArrayList<>();
            for (int i = 0; i < mc.getArguments().size(); i++) {
                Expression a = mc.getArguments().get(i);
                List<String> ts = i == 0 || targets.isEmpty() ? targetsOf(a, c) : List.of();
                if (ts.isEmpty()) walkExpr(a, c, held, READ);
                else targets.addAll(ts);
            }
            if (!targets.isEmpty()) start(c, start, targets, ln, mc, workers(scope, c), name, executorOf(scope, c));
            return;
        }
        Object recv = "?";
        if (scope == null || scope instanceof ThisExpr) {
            recv = "self";
        } else if (scope instanceof SuperExpr) {
            recv = "self";
        } else {
            FieldRef f = fieldOf(scope, c);
            if (f != null) {
                if (scope instanceof FieldAccessExpr fa && !(fa.getScope() instanceof ThisExpr || fa.getScope() instanceof SuperExpr)
                        && !isTypeName(fa.getScope())) {
                    walkExpr(fa.getScope(), c, held, READ);
                }
                access(c, f, "read", ln, "attribute", held, false);
                if (isContainer(f.info()) && lockKey(mc, c) == null) {
                    String rw = WRITE_OPS.contains(name) ? "write" : (READ_OPS.contains(name) || ITER_OPS.contains(name)) ? "read" : null;
                    if (rw != null) access(c, f, rw, ln, ITER_OPS.contains(name) ? "iter" : "item", held, isSyncType(f.info()));
                }
                recv = List.of(f.key());
            } else if (scope instanceof NameExpr local && localFieldKey(local, c, false) != null) {
                recv = List.of(localFieldKey(local, c, false));      // ``Config cf = this.config``
            } else if (scope instanceof NameExpr local && c.locals.contains(local.getNameAsString())) {
                recv = localRecv(local, c);                          // how the local's object is made
            } else if (!isTypeName(scope)) {
                walkExpr(scope, c, held, READ);
                Expression sc = scope;
                while (sc instanceof com.github.javaparser.ast.expr.EnclosedExpr en) sc = en.getInner();
                if (sc instanceof MethodCallExpr inner) {
                    recv = tempRecv(mc, inner, c);
                    // a write through an element the field's container hands back (``m.get(k).add(v)``)
                    if (WRITE_OPS.contains(name) && ELEMENT_OPS.contains(inner.getNameAsString())
                            && inner.getScope().isPresent()) {
                        FieldRef holder = fieldOf(inner.getScope().get(), c);
                        if (holder != null && isContainer(holder.info()))
                            access(c, holder, "write", ln, "item", held, isSyncType(holder.info()));
                    }
                }
            }
        }
        int fnBefore = c.fn.calls.size();
        for (Expression a : mc.getArguments()) walkExpr(a, c, held, READ);
        typedArgs(mc, c, fnBefore);
        // lock(), unlock(), tryLock(): not a call into the project; the wait, if any, is recorded on this path
        if (lockKey(mc, c) != null) {
            blockingLock(mc, c, ln, held);
            return;
        }
        List<String> targets = new ArrayList<>();
        String[] rtype = new String[1];
        String[] qt = new String[1];
        String status = resolveCall(mc, c, scope, targets, rtype, qt);
        call(c, ln, targets, status, mc.toString(), held, recv, false, rtype[0], qt[0]);
        c.fn.calls.get(c.fn.calls.size() - 1).put("method", name);
        c.fn.calls.get(c.fn.calls.size() - 1).put("at", at(mc));
        if ("proj".equals(status)) {                      // what each argument is, for the callee's parameters
            c.fn.calls.get(c.fn.calls.size() - 1).put("args", mc.getArguments().stream().map(a -> argKind(a, c)).toList());
        }
        if ("ext".equals(status)) jdkFill(mc, name, rtype[0], c, ln, held);
        blockingCall(mc, c, scope, ln, held);
    }

    /** Library methods that write into an array argument -> (declaring types, destination argument index). */
    private static final Map<String, Map.Entry<Set<String>, Integer>> FILLS = Map.of(
            "getChars", Map.entry(Set.of("java.lang.String", "java.lang.StringBuilder", "java.lang.StringBuffer",
                    "java.lang.AbstractStringBuilder"), 2),
            "arraycopy", Map.entry(Set.of("java.lang.System"), 2),
            "fill", Map.entry(Set.of("java.util.Arrays"), 0),
            "setAll", Map.entry(Set.of("java.util.Arrays"), 0),
            "read", Map.entry(Set.of("java.io.InputStream", "java.io.Reader", "java.io.FilterInputStream",
                    "java.io.BufferedInputStream", "java.io.BufferedReader", "java.io.InputStreamReader",
                    "java.io.DataInputStream", "java.io.FileInputStream", "java.io.ByteArrayInputStream"), 0));

    /** A library call that fills an array argument (``sbuf.getChars(0, n, buf, 0)``) writes the field passed there,
     *  at the call's line, under the locks held there. */
    private void jdkFill(MethodCallExpr mc, String name, String rtype, Ctx c, int ln, Set<String> held) {
        Map.Entry<Set<String>, Integer> fill = FILLS.get(name);
        if (fill == null || rtype == null || !fill.getKey().contains(rtype) || mc.getArguments().size() <= fill.getValue())
            return;
        FieldRef f = fieldOf(mc.getArguments().get(fill.getValue()), c);
        if (f != null) access(c, f, "write", ln, "item", held, false);
    }

    /** A call's place, by its method name's position (a chain's calls all begin where the chain does). */
    private static String at(MethodCallExpr mc) {
        return mc.getName().getBegin().map(p -> p.line + ":" + p.column).orElse("?");
    }

    /** The receiver of {@code mc} is the call {@code inner}: the chain's root (its innermost call whose receiver is
     *  not a call), the calls between the root and {@code mc}, and whether the chain's value is used after it. */
    private Map<String, Object> tempRecv(MethodCallExpr mc, MethodCallExpr inner, Ctx c) {
        List<String> via = new ArrayList<>();
        MethodCallExpr root = inner;
        while (root.getScope().orElse(null) instanceof MethodCallExpr y) {
            via.add(0, at(root));
            root = y;
        }
        MethodCallExpr top = mc;
        while (top.getParentNode().orElse(null) instanceof MethodCallExpr p && p.getScope().orElse(null) == top) {
            top = p;
        }
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("temp", c.fn.q + "@" + at(root));
        r.put("root", valueKind(root, c));
        r.put("via", via);
        r.put("used", !(top.getParentNode().orElse(null) instanceof com.github.javaparser.ast.stmt.ExpressionStmt));
        return r;
    }

    /** For each lambda or method reference passed to a project method, the declared type of the parameter it is
     *  passed as (``usingWatcher(Watcher w)`` given ``e -> ...``), from the solver, recorded in ``typed_args``,
     *  with the parameter position it binds (``index``). When the solver fails, pass-1 data proves the binding
     *  (§3A.0) or the row is omitted: no type is guessed. */
    private void typedArgs(MethodCallExpr mc, Ctx c, int fnBefore) {
        List<Expression> args = mc.getArguments();
        if (args.stream().noneMatch(a -> a instanceof LambdaExpr || a instanceof MethodReferenceExpr)) return;
        ResolvedMethodDeclaration rm = safe(mc::resolve);
        List<Model.Overload> candidates = null;   // the fallback's provable overloads, when the solver fails
        String targetQ = null;                    // their merged target, whose rows the copies key on
        String targetCls = null, targetFile = null;   // the class and file their types are written in
        if (rm == null) {
            List<String> ts = new ArrayList<>();
            if ("proj".equals(resolveCall(mc, c, mc.getScope().orElse(null), ts, new String[1], null)) && ts.size() == 1) {
                candidates = provableOverloads(mc, c, ts.get(0));
                if (candidates != null) {
                    targetQ = ts.get(0);
                    targetCls = ts.get(0).substring(0, ts.get(0).lastIndexOf('.'));
                    targetFile = m.classes.get(targetCls).file;
                }
            }
            if (candidates == null) return;
        } else {
            String decl = safe(() -> qname(rm.declaringType()));
            if (decl == null || !m.classes.containsKey(decl)) return;
        }
        for (int i = 0; i < args.size(); i++) {
            Expression a = args.get(i);
            if (!(a instanceof LambdaExpr || a instanceof MethodReferenceExpr)) continue;
            String t;
            boolean prequalified;
            int index;
            if (rm != null) {
                final int k = Math.min(i, rm.getNumberOfParams() - 1);
                index = k;      // the parameter position the argument binds: a varargs-tail body binds n-1
                t = safe(() -> rm.getParam(k).getType().describe());
                if (t == null) {
                    t = safe(() -> rm.toAst().map(n -> ((com.github.javaparser.ast.body.CallableDeclaration<?>) n)
                            .getParameter(k).getType().asString()).orElse(null));
                }
                prequalified = false;
            } else {
                t = fallbackType(candidates, targetCls, targetFile, a, i);
                prequalified = true;
                index = i;      // the fallback proves only fixed-arity bindings, so i is the parameter position
            }
            if (t == null) continue;
            String type = prequalified ? t : m.qualifyName(t.replaceAll("<.*", ""), file, c.cls);
            List<String> targets = a instanceof LambdaExpr le ? List.of(lambda(le, c)) : methodRef((MethodReferenceExpr) a, c);
            if (targets.isEmpty()) continue;
            Map<String, Object> r = new LinkedHashMap<>();
            r.put("type", type);
            r.put("targets", targets);
            r.put("function", c.fn.q);
            r.put("line", line(a));
            r.put("index", index);
            m.typedArgs.add(r);
            if (rm != null) {
                if (c.overload != null) {   // the caller's own row carries its rows
                    Model.Fn o = m.overloadRows.get(c.overload);
                    if (o != null) o.typedArgs.add(r);
                }
            } else {
                copyFallback(r, targetQ, candidates, targetCls, targetFile);
            }
        }
    }

    /** The fallback row under each candidate overload's own key: the union proof holds for each member, so each
     *  member carries the copy. A candidate whose parameters cannot be spelled is skipped (merged-only). */
    private void copyFallback(Map<String, Object> r, String targetQ, List<Model.Overload> candidates,
                              String targetCls, String targetFile) {
        for (Model.Overload o : candidates) {
            List<String> ps = new ArrayList<>();
            for (String p : o.params) {
                String t = overloadParam(p, targetFile, targetCls);
                if (t == null) {
                    ps = null;
                    break;
                }
                ps.add(t);
            }
            if (ps == null) continue;
            Model.Fn f = m.overloadForCopy(targetQ + "/" + ps.size() + ":" + String.join(",", ps), targetCls,
                    targetFile);
            if (f != null) f.typedArgs.add(r);
        }
    }

    /** Clauses 1-4 of the fallback's soundness rule: the target's overloads, or null when the binding is
     *  not provable from pass-1 data. (1) is the caller's single project target; (2) the receiver's static type is
     *  the target class itself, since an inherited method's overload set lives up the hierarchy, where the fallback
     *  does not go; (3) the hierarchy contributes no same-name method the candidates would miss; (4) every candidate
     *  overload has fixed arity n. */
    private List<Model.Overload> provableOverloads(MethodCallExpr mc, Ctx c, String target) {
        int dot = target.lastIndexOf('.');
        String cls = target.substring(0, dot), name = target.substring(dot + 1);
        Expression scope = mc.getScope().orElse(null);
        String recv = (scope == null || scope instanceof ThisExpr || scope instanceof SuperExpr) ? c.cls
                : typeOf(scope, c);
        if (recv == null || !recv.equals(cls)) return null;
        if (!hierarchyClean(cls, name)) return null;
        List<Model.Overload> ovs = m.overloads.get(target);
        if (ovs == null || ovs.isEmpty()) return null;
        int n = mc.getArguments().size();
        for (Model.Overload o : ovs) {
            if (o.varargs || o.params.size() != n) return null;
        }
        return ovs;
    }

    /** Clause 3: no same-name method anywhere the candidates would miss — no project base of the target declares
     *  the name (pass-1 {@code methods} sets, bases and superinterfaces transitively), and no library base does
     *  either (reflection over the JDK, the {@link #jdkReturnType} pattern, the implicit {@code java.lang.Object}
     *  included). An unknown base — another module, an unresolvable spelling — is unprovable and omits (M1). */
    private boolean hierarchyClean(String cls, String name) {
        Model.ClassInfo ci = m.classes.get(cls);
        if (ci == null) return false;
        Set<String> seen = new HashSet<>();
        List<String> work = new ArrayList<>(ci.bases);
        while (!work.isEmpty()) {
            String b = work.remove(0);
            if (!seen.add(b)) continue;
            Model.ClassInfo bc = m.classes.get(b);
            if (bc != null) {
                if (bc.methods.contains(name)) return false;
                work.addAll(bc.bases);
            } else if (b.startsWith("java.")) {
                if (!jdkClean(b, name)) return false;
            } else {
                return false;
            }
        }
        return jdkClean("java.lang.Object", name);
    }

    /** No method named {@code name} anywhere up the JDK type's hierarchy — its superclasses and, transitively, its
     *  superinterfaces. False on any declaration or any reflection failure. Only {@code java.*} classes are looked
     *  up, never initialised: no project or third-party code is loaded. */
    private static boolean jdkClean(String type, String name) {
        Class<?> k = loadJdk(type);
        if (k == null) return false;
        Set<Class<?>> seen = new HashSet<>();
        List<Class<?>> work = new ArrayList<>(List.of(k));
        while (!work.isEmpty()) {
            Class<?> c = work.remove(0);
            if (!seen.add(c)) continue;
            java.lang.reflect.Method[] ms;
            try {
                ms = c.getDeclaredMethods();
            } catch (Exception | LinkageError e) {
                return false;
            }
            for (java.lang.reflect.Method mm : ms) {
                if (mm.getName().equals(name)) return false;
            }
            try {
                if (c.getSuperclass() != null) work.add(c.getSuperclass());
                work.addAll(List.of(c.getInterfaces()));
            } catch (Exception | LinkageError e) {
                return false;
            }
        }
        return true;
    }

    /** A {@code java.*} class, loaded but never initialised; null when it cannot be loaded. */
    private static Class<?> loadJdk(String type) {
        if (!type.startsWith("java.")) return null;
        String n = type;
        for (int tries = 0; tries < 3; tries++) {
            try {
                return Class.forName(n, false, ClassLoader.getPlatformClassLoader());
            } catch (ClassNotFoundException | LinkageError ex) {
                int i = n.lastIndexOf('.');                  // a nested class: java.util.Map.Entry -> Map$Entry
                if (i < 0 || !Character.isUpperCase(n.charAt(n.lastIndexOf('.', i - 1) + 1))) return null;
                n = n.substring(0, i) + "$" + n.substring(i + 1);
            }
        }
        return null;
    }

    /** A JDK SAM shape elimination knows (the facts layer pins the same six with its fixtures): the SAM's method,
     *  its arity, and whether it returns void. */
    private record Sam(String method, int arity, boolean isVoid) {
    }

    private static final Map<String, Sam> SAMS = Map.of(
            "java.lang.Runnable", new Sam("run", 0, true),
            "java.util.function.Supplier", new Sam("get", 0, false),
            "java.util.concurrent.Callable", new Sam("call", 0, false),
            "java.util.function.Consumer", new Sam("accept", 1, true),
            "java.util.function.Function", new Sam("apply", 1, false),
            "java.util.function.Predicate", new Sam("test", 1, false));

    /** Clause 5: the type at index {@code i} the site provably binds — the agreed type, or, for a lambda, the
     *  unique survivor of shape elimination; null (omit) otherwise. A method reference gets no shape elimination
     *  (its arity hides behind the unresolved reference), and a type outside the SAM table cannot be evaluated,
     *  so it stays a candidate and blocks uniqueness. Types are qualified against the target's own file, where
     *  their spellings are written. */
    private String fallbackType(List<Model.Overload> ovs, String targetCls, String targetFile, Expression a, int i) {
        List<String> types = new ArrayList<>();
        for (Model.Overload o : ovs) types.add(m.qualifyName(o.params.get(i), targetFile, targetCls));
        List<String> distinct = types.stream().distinct().toList();
        if (distinct.size() == 1) return distinct.get(0);
        if (!(a instanceof LambdaExpr le)) return null;
        List<String> survivors = new ArrayList<>();
        for (String t : distinct) {
            if (!eliminated(t, le)) survivors.add(t);
        }
        return survivors.size() == 1 ? survivors.get(0) : null;
    }

    /** The candidate is provably incompatible with the lambda's shape, under JLS 15.12.2.1 congruence: a lambda
     *  whose arity differs from the SAM's cannot bind it, and a lambda that provably returns a value cannot bind
     *  a void SAM. A void-bodied lambda eliminates nothing — void-compatible lambdas can bind value SAMs. */
    private static boolean eliminated(String type, LambdaExpr le) {
        Sam sam = SAMS.get(type);
        if (sam == null) return false;
        if (le.getParameters().size() != sam.arity()) return true;
        return sam.isVoid() && returnsValue(le);
    }

    /** The lambda provably returns a value: a block body containing a {@code return <expr>;} of its own — not a
     *  nested lambda's or class's — or an expression body that is not a possible statement expression. */
    private static boolean returnsValue(LambdaExpr le) {
        Statement body = le.getBody();
        if (body instanceof ExpressionStmt es) return !maybeStatementExpression(es.getExpression());
        if (!(body instanceof BlockStmt)) return false;
        for (com.github.javaparser.ast.stmt.ReturnStmt r
                : body.findAll(com.github.javaparser.ast.stmt.ReturnStmt.class)) {
            if (r.getExpression().isEmpty()) continue;
            Node p = r.getParentNode().orElse(null);
            while (p != null && p != le && !(p instanceof LambdaExpr)
                    && !(p instanceof com.github.javaparser.ast.body.CallableDeclaration<?>)) {
                p = p.getParentNode().orElse(null);
            }
            if (p == le) return true;
        }
        return false;
    }

    /** The conservative syntactic test (M2): an invocation, an assignment, an increment or decrement, or a
     *  {@code new} — parentheses unwrapped — counts as a possible statement expression, since resolution is
     *  unavailable on this path. Only other expression shapes prove a value. */
    private static boolean maybeStatementExpression(Expression e) {
        while (e instanceof com.github.javaparser.ast.expr.EnclosedExpr en) e = en.getInner();
        if (e instanceof MethodCallExpr || e instanceof AssignExpr || e instanceof ObjectCreationExpr) return true;
        if (e instanceof UnaryExpr u) {
            UnaryExpr.Operator op = u.getOperator();
            return op == UnaryExpr.Operator.PREFIX_INCREMENT || op == UnaryExpr.Operator.PREFIX_DECREMENT
                    || op == UnaryExpr.Operator.POSTFIX_INCREMENT || op == UnaryExpr.Operator.POSTFIX_DECREMENT;
        }
        return false;
    }

    /** A type's qualified name, with an anonymous class named by its place in the source
     *  ({@code Anonymous@<line>:<column>}) instead of JavaParser's {@code Anonymous-<random UUID>}. */
    private static String qname(com.github.javaparser.resolution.declarations.ResolvedReferenceTypeDeclaration t) {
        String q = t.getQualifiedName();
        if (q != null && q.contains("Anonymous-")
                && t instanceof com.github.javaparser.symbolsolver.javaparsermodel.declarations.JavaParserAnonymousClassDeclaration a) {
            String pos = a.toAst().flatMap(n -> n.getBegin()).map(p -> p.line + ":" + p.column).orElse("?");
            q = q.replaceAll("Anonymous-[0-9a-fA-F-]{36}", "Anonymous@" + pos);
        }
        return q;
    }

    private String resolveCall(MethodCallExpr mc, Ctx c, Expression scope, List<String> targets, String[] rtype,
                               String[] qt) {
        String name = mc.getNameAsString();
        ResolvedMethodDeclaration rm = safe(mc::resolve);
        if (rm != null) {
            String decl = safe(() -> qname(rm.declaringType()));
            if (decl != null && m.classes.containsKey(decl)) {
                targets.add(decl + "." + name);
                if (qt != null) qt[0] = qualifiedBind(rm, decl, name);
                return "proj";
            }
            if (decl != null) {
                rtype[0] = decl;
                return "ext";
            }
        }
        // by the receiver's declared type: a local, a parameter, a field, a class name for a static call
        if (scope != null && !(scope instanceof ThisExpr) && !(scope instanceof SuperExpr)) {
            String type = typeOf(scope, c);
            if (type != null && m.classes.containsKey(type)) {
                String t = findMethod(type, name, false);
                targets.add(t != null ? t : type + "." + name);
                return "proj";
            }
            if (type != null && type.contains(".")) {
                rtype[0] = type;
                return "ext";
            }
        }
        // fallbacks by name: the enclosing class and its project bases, or a field's declared project type
        if (scope == null || scope instanceof ThisExpr || scope instanceof SuperExpr) {
            for (String k = c.cls; k != null; k = outer(k)) {
                String t = findMethod(k, name, scope instanceof SuperExpr);
                if (t != null) {
                    targets.add(t);
                    return "proj";
                }
                if (scope != null) break;
            }
            return "unresolved";
        }
        FieldRef f = fieldOf(scope, c);
        if (f != null && f.info() != null && m.classes.containsKey(f.info().type)) {
            String t = findMethod(f.info().type, name, false);
            if (t != null) {
                targets.add(t);
                return "proj";
            }
        }
        if (f != null && f.info() != null && !f.info().type.isEmpty() && !m.classes.containsKey(f.info().type)
                && f.info().type.contains(".")) {
            return "ext";
        }
        return "unresolved";
    }

    /** The overload the solver proved, as a side-table key ({@code decl.name/arity:params}), or null when a
     *  parameter type cannot be spelled the way emission spells it. A candidate until
     *  {@link Model#sealQualified} keeps it: the target's walk may not have arrived yet. */
    private String qualifiedBind(ResolvedMethodDeclaration rm, String decl, String name) {
        Integer n = safe(rm::getNumberOfParams);
        if (n == null) return null;
        Model.ClassInfo ci = m.classes.get(decl);
        String inFile = ci == null ? file : ci.file;
        List<String> ps = new ArrayList<>();
        for (int k = 0; k < n; k++) {
            final int i = k;
            String t = safe(() -> rm.getParam(i).getType().describe());
            if (t == null) return null;
            String p = overloadParam(t, inFile, decl);
            if (p == null) return null;
            ps.add(p);
        }
        return decl + "." + name + "/" + n + ":" + String.join(",", ps);
    }

    private String findMethod(String cls, String name, boolean skipSelf) {
        Set<String> seen = new HashSet<>();
        List<String> work = new ArrayList<>(List.of(cls));
        boolean first = true;
        while (!work.isEmpty()) {
            String k = work.remove(0);
            if (!seen.add(k)) continue;
            Model.ClassInfo ci = m.classes.get(k);
            // the methods pass 1 declared, not only the functions pass 2 has walked so far
            if (!(first && skipSelf) && ((ci != null && ci.methods.contains(name)) || m.functions.containsKey(k + "." + name))) {
                return k + "." + name;
            }
            first = false;
            if (ci != null) work.addAll(ci.bases);
        }
        return null;
    }

    private String outer(String cls) {
        int i = cls.lastIndexOf('.');
        if (i < 0) return null;
        String o = cls.substring(0, i);
        return m.classes.containsKey(o) ? o : null;
    }

    private void walkNew(ObjectCreationExpr oc, Ctx c, Set<String> held) {
        int ln = line(oc);
        String type = Model.qualify(oc.getType());
        if (!m.classes.containsKey(type)) {
            // the solver can fail on a project class (a project Thread subclass, say); qualify it as valueKind does
            String q = m.qualifyName(oc.getType().getNameWithScope(), file, c.cls);
            if (q != null && m.classes.containsKey(q)) type = q;
        }
        boolean thread = type.equals("java.lang.Thread") || type.equals("Thread") || extendsThread(type);
        if (oc.getAnonymousClassBody().isPresent()) {
            String anon = c.fn.q + "$anon@" + ln + ":" + oc.getBegin().map(p -> p.column).orElse(0);
            List<String> methods = new ArrayList<>();
            for (BodyDeclaration<?> b : oc.getAnonymousClassBody().get()) {
                if (b instanceof MethodDeclaration md && md.getBody().isPresent()) {
                    Ctx a = new Ctx();
                    a.cls = c.cls;
                    a.overload = c.overload;   // a typed-args row inside still attributes to the enclosing overload
                    a.ownBody = false;         // its calls are its own rows, never the enclosing overload's
                    a.fn = m.fn(anon + "." + md.getNameAsString(), c.cls, file, "anonymous", module);
                    a.fn.anonType = m.classes.containsKey(type) ? type : m.qualifyName(oc.getType().getNameWithScope(), file, c.cls);
                    a.fn.start = Math.min(a.fn.start, line(md));
                    a.fn.end = Math.max(a.fn.end, md.getEnd().map(p -> p.line).orElse(0));
                    a.locals.addAll(c.locals);
                    md.getParameters().forEach(p -> a.locals.add(p.getNameAsString()));
                    collectLocals(md, a.locals);
                    walkStmt(md.getBody().get(), a, new TreeSet<>());
                    a.fn.returnsSelf = returnsSelf(md);
                    a.fn.publishesSelf = publishesSelf(md);
                    methods.add(a.fn.q);
                }
            }
            oc.getArguments().forEach(x -> walkExpr(x, c, held, READ));
            List<String> runs = methods.stream().filter(q -> q.endsWith(".run") || q.endsWith(".call")).toList();
            if (thread && !runs.isEmpty()) {
                start(c, "thread", runs, ln, oc, null, "Thread");
            } else if (!c.startArg && !methods.isEmpty()) {
                call(c, ln, methods, "arg", "new " + oc.getTypeAsString() + "() {...}", held, "?", true);
            }
            return;
        }
        if (thread) {
            List<String> targets = new ArrayList<>();
            // a project Thread subclass runs its own run(); its constructor's arguments are not tasks (taking
            // new WorkerThread(this, resources) as a task would name a target run() that does not exist)
            boolean sub = extendsThread(type);
            for (Expression a : oc.getArguments()) {
                List<String> ts = !sub && targets.isEmpty() ? targetsOf(a, c) : List.of();
                if (ts.isEmpty()) walkExpr(a, c, held, READ);
                else targets.addAll(ts);
            }
            if (sub) targets.add(type + ".run");
            if (!targets.isEmpty()) start(c, "thread", targets, ln, oc, null, "Thread");
            if (m.classes.containsKey(type)) call(c, ln, List.of(type + ".<init>"), "proj", "new " + type, held, "?", false);
            return;
        }
        oc.getArguments().forEach(x -> walkExpr(x, c, held, READ));
        if (m.classes.containsKey(type)) {
            call(c, ln, List.of(type + ".<init>"), "proj", "new " + oc.getTypeAsString(), held, "?", false);
            c.fn.calls.get(c.fn.calls.size() - 1).put("args", oc.getArguments().stream().map(a -> argKind(a, c)).toList());
        }
    }

    private boolean extendsThread(String type) {
        Set<String> seen = new HashSet<>();
        List<String> work = new ArrayList<>(List.of(type));
        while (!work.isEmpty()) {
            String k = work.remove(0);
            if (!seen.add(k)) continue;
            Model.ClassInfo ci = m.classes.get(k);
            if (ci == null) continue;
            for (String b : ci.bases) {
                if (b.equals("java.lang.Thread") || b.equals("Thread")) return true;
                work.add(b);
            }
        }
        return false;
    }

    /** The functions a start runs for its argument: a lambda, a method reference, an anonymous class's run/call,
     *  or an object of a project class (its run, call). Empty when none is known. */
    private List<String> targetsOf(Expression a, Ctx c) {
        if (a instanceof LambdaExpr le) return List.of(lambda(le, c));
        if (a instanceof MethodReferenceExpr mr) return methodRef(mr, c);
        if (a instanceof NameExpr v && c.locals.contains(v.getNameAsString())) {
            List<String> ts = localTask(v, c);              // Runnable r = () -> ...; executor.execute(r)
            if (!ts.isEmpty()) return ts;
        }
        if (a instanceof ObjectCreationExpr oc) {
            if (oc.getAnonymousClassBody().isPresent()) {
                String anon = c.fn.q + "$anon@" + line(oc) + ":" + oc.getBegin().map(p -> p.column).orElse(0);
                boolean saved = c.startArg;
                c.startArg = true;
                walkNew(oc, c, new TreeSet<>());
                c.startArg = saved;
                List<String> out = new ArrayList<>();
                for (String q : List.of(anon + ".run", anon + ".call")) if (m.functions.containsKey(q)) out.add(q);
                return out;
            }
            String type = Model.qualify(oc.getType());
            if (m.classes.containsKey(type)) {
                walkNew(oc, c, new TreeSet<>());
                return runOf(type);
            }
            return List.of();
        }
        String type = typeOf(a, c);
        if (type != null && m.classes.containsKey(type)) return runOf(type);
        return List.of();
    }

    /** The tasks a local holds when every value its enclosing callable gives it is a lambda or a method reference
     *  (Ehcache's {@code Runnable reconnectTask = () -> {...}; CompletableFuture.runAsync(reconnectTask, ...)}); empty
     *  when any value is something else, so a local that may hold another task gives no start. */
    private List<String> localTask(NameExpr v, Ctx c) {
        String name = v.getNameAsString();
        if (!resolving.add(c.fn.q + "#task#" + name)) return List.of();
        try {
            Node scope = v;
            while (scope != null && !(scope instanceof com.github.javaparser.ast.body.CallableDeclaration<?>)
                    && !(scope instanceof LambdaExpr)) {
                scope = scope.getParentNode().orElse(null);
            }
            if (scope == null) return List.of();
            List<Expression> values = new ArrayList<>();
            for (VariableDeclarator d : scope.findAll(VariableDeclarator.class)) {
                if (d.getNameAsString().equals(name) && d.getInitializer().isPresent()) values.add(d.getInitializer().get());
            }
            for (AssignExpr x : scope.findAll(AssignExpr.class)) {
                if (x.getTarget() instanceof NameExpr t && t.getNameAsString().equals(name)) values.add(x.getValue());
            }
            List<String> out = new ArrayList<>();
            for (Expression e : values) {
                if (!(e instanceof LambdaExpr) && !(e instanceof MethodReferenceExpr)) return List.of();
                for (String t : targetsOf(e, c)) if (!out.contains(t)) out.add(t);
            }
            return out;
        } finally {
            resolving.remove(c.fn.q + "#task#" + name);
        }
    }

    private List<String> runOf(String type) {
        List<String> out = new ArrayList<>();
        for (String n : List.of("run", "call")) {
            String q = findMethod(type, n, false);
            if (q != null) out.add(q);
        }
        if (out.isEmpty()) out.add(type + ".run");
        return out;
    }

    private String lambda(LambdaExpr le, Ctx c) {
        String q = c.fn.q + "$lambda@" + line(le) + ":" + le.getBegin().map(p -> p.column).orElse(0);
        if (m.functions.containsKey(q)) return q;
        Ctx a = new Ctx();
        a.cls = c.cls;
        a.overload = c.overload;   // a typed-args row inside still attributes to the enclosing overload
        a.ownBody = false;         // its calls are its own rows, never the enclosing overload's
        a.fn = m.fn(q, c.cls, file, "lambda", module);
        a.fn.start = line(le);
        a.fn.end = le.getEnd().map(p -> p.line).orElse(a.fn.start);
        a.locals.addAll(c.locals);
        le.getParameters().forEach(p -> a.locals.add(p.getNameAsString()));
        collectLocals(le, a.locals);
        Statement body = le.getBody();
        if (body instanceof ExpressionStmt es) walkExpr(es.getExpression(), a, new TreeSet<>(), READ);
        else walkStmt(body, a, new TreeSet<>());
        return q;
    }

    private List<String> methodRef(MethodReferenceExpr mr, Ctx c) {
        ResolvedMethodDeclaration rm = safe(mr::resolve);
        String name = mr.getIdentifier();
        if (rm != null) {
            String decl = safe(() -> qname(rm.declaringType()));
            if (decl != null && m.classes.containsKey(decl)) return List.of(decl + "." + name);
            if (decl != null) return List.of();
        }
        Expression sc = mr.getScope();
        if (sc instanceof ThisExpr || sc instanceof SuperExpr) {
            String t = findMethod(c.cls, name, sc instanceof SuperExpr);
            return t == null ? List.of() : List.of(t);
        }
        return List.of();
    }

    private String startKind(MethodCallExpr mc, Ctx c) {
        String name = mc.getNameAsString();
        Expression scope = mc.getScope().orElse(null);
        if (scope == null || mc.getArguments().isEmpty()) return null;
        if ((name.equals("runAsync") || name.equals("supplyAsync")) && scope.toString().endsWith("CompletableFuture")) {
            return "pool";
        }
        String type = typeOf(scope, c);
        if (name.equals("schedule") && type != null && type.equals("java.util.Timer")) return "thread";
        if (!EXECUTOR_OPS.contains(name)) return null;
        if (type != null && isExecutor(type, scope)) return "pool";
        if (type == null) {
            String s = scope.toString().toLowerCase();
            if (s.contains("executor") || s.endsWith("pool") || s.contains("scheduler")) return "pool";
        }
        return null;
    }

    private boolean isExecutor(String type, Expression scope) {
        if (type.startsWith("java.util.concurrent.") && (type.contains("Executor") || type.endsWith("ForkJoinPool"))) {
            return true;
        }
        ResolvedType rt = safe(scope::calculateResolvedType);
        if (rt != null && rt.isReferenceType()) {
            List<ResolvedReferenceType> anc = safe(() -> rt.asReferenceType().getAllAncestors());
            if (anc != null) {
                for (ResolvedReferenceType r : anc) {
                    if (r.getQualifiedName().equals("java.util.concurrent.Executor")) return true;
                }
            }
        }
        return false;
    }

    private String typeOf(Expression e, Ctx c) {
        if (e instanceof ThisExpr) return c.cls;
        FieldRef f = fieldOf(e, c);
        if (f != null && f.info() != null && !f.info().type.isEmpty()) return f.info().type;
        if (e instanceof NameExpr n) {
            String t = localType(n, c);
            if (t != null) return t;
            String nm = n.getNameAsString();
            if (!c.locals.contains(nm) && !nm.isEmpty() && Character.isUpperCase(nm.charAt(0))) {
                String q = m.qualifyName(nm, file, c.cls);
                if (m.classes.containsKey(q) || q.contains(".")) return q;
            }
        }
        ResolvedType rt = safe(e::calculateResolvedType);
        if (rt != null && rt.isReferenceType()) return rt.asReferenceType().getQualifiedName();
        if (e instanceof MethodCallExpr mc) {
            // when the solver cannot type a call, the project method's declared return type does
            boolean own = mc.getScope().isEmpty() || mc.getScope().get() instanceof ThisExpr;
            String owner = own ? c.cls : typeOf(mc.getScope().get(), c);
            String d = declaredReturn(owner, mc.getNameAsString(), own);
            if (d != null) return d;
            // the receiver's type once (a this. receiver's is c.cls); typing it again here made chains 2^n
            if (mc.getScope().isPresent() && owner != null) {
                return jdkReturnType(owner, mc.getNameAsString(), mc.getArguments().size());
            }
        }
        return null;
    }

    /** The declared return type of project method {@code name} on {@code owner} or its project bases (and, for an
     *  unscoped call, the classes enclosing it), when one is recorded and agreed; null otherwise. */
    private String declaredReturn(String owner, String name, boolean unscoped) {
        for (String start = owner; start != null; start = unscoped ? outer(start) : null) {
            Set<String> seen = new HashSet<>();
            List<String> work = new ArrayList<>(List.of(start));
            while (!work.isEmpty()) {
                String k = work.remove(0);
                if (!seen.add(k)) continue;
                String t = m.returnTypes.get(k + "." + name);
                if (t != null) return t.isEmpty() ? null : t;
                Model.ClassInfo ci = m.classes.get(k);
                if (ci != null) work.addAll(ci.bases);
            }
        }
        return null;
    }

    /** The erased return type of a JDK class's public method {@code name} with {@code arity} parameters, read
     *  by reflection when every such overload agrees on one {@code java.*} reference type; null otherwise. Only
     *  {@code java.*} classes are looked up, never initialised: no project or third-party code is loaded. */
    static String jdkReturnType(String type, String name, int arity) {
        Class<?> k = loadJdk(type);
        if (k == null) return null;
        String out = null;
        for (java.lang.reflect.Method mm : k.getMethods()) {
            if (!mm.getName().equals(name) || mm.getParameterCount() != arity || mm.isBridge()) continue;
            Class<?> r = mm.getReturnType();
            if (r.isPrimitive() || r.isArray()) return null;
            String q = r.getName().replace('$', '.');
            if (out != null && !out.equals(q)) return null;
            out = q;
        }
        return out != null && out.startsWith("java.") ? out : null;
    }

    /** The declared type of a local or a parameter, from its declaration in the enclosing callable (``var``: the
     *  class of its {@code new} initialiser), qualified by {@code Model.qualifyName}; null when not found. */
    private String localType(NameExpr n, Ctx c) {
        String name = n.getNameAsString();
        if (!c.locals.contains(name)) return null;
        Node cur = n;
        while (cur != null) {
            for (Node ch : List.of(cur)) {
                if (ch instanceof com.github.javaparser.ast.body.CallableDeclaration<?> cd) {
                    for (Parameter p : cd.getParameters()) {
                        if (p.getNameAsString().equals(name)) return m.qualifyName(p.getType().asString(), file, c.cls);
                    }
                } else if (ch instanceof LambdaExpr le) {
                    for (Parameter p : le.getParameters()) {
                        if (p.getNameAsString().equals(name) && !p.getType().isUnknownType()) {
                            return m.qualifyName(p.getType().asString(), file, c.cls);
                        }
                    }
                }
                for (VariableDeclarator v : ch.findAll(VariableDeclarator.class)) {
                    if (!v.getNameAsString().equals(name) || v.getParentNode().orElse(null) instanceof FieldDeclaration) continue;
                    if (v.getType().isVarType()) {
                        if (v.getInitializer().orElse(null) instanceof ObjectCreationExpr oc) {
                            return m.qualifyName(oc.getType().asString(), file, c.cls);
                        }
                        return null;
                    }
                    return m.qualifyName(v.getType().asString(), file, c.cls);
                }
            }
            if (cur instanceof com.github.javaparser.ast.body.CallableDeclaration<?> || cur instanceof TypeDeclaration<?>) break;
            cur = cur.getParentNode().orElse(null);
        }
        return null;
    }

    private Integer workers(Expression scope, Ctx c) {
        FieldRef f = scope == null ? null : fieldOf(scope, c);
        if (f != null && f.info() != null && (f.info().init.contains("newSingleThreadExecutor")
                || f.info().init.contains("newSingleThreadScheduledExecutor"))) {
            return 1;
        }
        return null;
    }

    /** The field a start's receiver names (the executor it submits to), or null. */
    private String executorOf(Expression scope, Ctx c) {
        FieldRef f = scope == null ? null : fieldOf(scope, c);
        return f == null ? null : f.key();
    }

    private void start(Ctx c, String kind, List<String> targets, int line, Node n, Integer workers, String api) {
        start(c, kind, targets, line, n, workers, api, null);
    }

    private void start(Ctx c, String kind, List<String> targets, int line, Node n, Integer workers, String api,
                       String executor) {
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("kind", kind);
        r.put("targets", new ArrayList<>(new TreeSet<>(targets)));
        r.put("function", c.fn.q);
        r.put("file", file);
        r.put("line", line);
        String t = n.toString().replaceAll("\\s+", " ");
        r.put("text", t.length() > 160 ? t.substring(0, 160) : t);
        r.put("workers", workers);
        r.put("api", api);
        r.put("executor", executor);
        m.starts.add(r);
    }

    // -- throws rows --------------------------------------------------------------------------------------
    /** A catch handler's row: its span and its caught type, qualified at emission. A type that does not
     *  resolve keeps its as-written spelling with resolved false; a clause the walker cannot parse keeps
     *  today's bare span — omit, don't guess. */
    private Object catchRow(CatchClause cc, Ctx c) {
        int hs = line(cc.getBody()), he = endLine(cc.getBody());
        String spelling = safe(() -> cc.getParameter().getType().asString());
        if (spelling == null || spelling.isEmpty()) return List.of(hs, he);
        String q = m.qualifyName(spelling, file, c.cls);
        boolean resolved = !q.equals(spelling) || m.classes.containsKey(q) || loadJdk(q) != null;
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("line", hs);
        r.put("end", he);
        r.put("type", q);
        r.put("resolved", resolved);
        return r;
    }

    /** A throw's row: its line and what it throws — a constructed throwable (new, with its type where
     *  resolved), a rethrown caught parameter (param, with the handler's span), or anything else (other). */
    private Map<String, Object> throwRow(com.github.javaparser.ast.stmt.ThrowStmt th, Ctx c) {
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("line", line(th));
        Expression e = th.getExpression();
        while (e instanceof com.github.javaparser.ast.expr.EnclosedExpr en) e = en.getInner();
        if (e instanceof ObjectCreationExpr oc) {
            r.put("kind", "new");
            r.put("type", thrownType(oc, c));
        } else if (e instanceof NameExpr n) {
            List<Integer> handler = caughtParam(n, th);
            if (handler != null) {
                r.put("kind", "param");
                r.put("handler", handler);
            } else {
                r.put("kind", "other");
            }
        } else {
            r.put("kind", "other");
        }
        return r;
    }

    /** The constructed throwable's type, qualified where it resolves, else null. */
    private String thrownType(ObjectCreationExpr oc, Ctx c) {
        String spelling = safe(() -> oc.getType().getNameWithScope());
        if (spelling == null || spelling.isEmpty()) return null;
        String q = m.qualifyName(spelling, file, c.cls);
        if (q.equals(spelling) && !m.classes.containsKey(q) && loadJdk(q) == null) return null;
        return q;
    }

    /** The enclosing catch's span when {@code n} is the parameter it catches, else null. The nearest
     *  enclosing clause with the name wins (a nested clause with the same name shadows, as Java scoping says);
     *  the name must then resolve to a parameter: the solver honours shadowing, so a shadowing local, loop
     *  variable or pattern variable resolves to a non-parameter and is not a rethrow, while a method or lambda
     *  parameter with the name is either illegal (a catch parameter cannot share its enclosing callable's
     *  parameter name) or behind a boundary below. A boundary crossed first — a lambda, a nested callable or
     *  class — is a deferred throw, not the handler rethrowing. Unresolvable is not param. */
    private List<Integer> caughtParam(NameExpr n, com.github.javaparser.ast.stmt.ThrowStmt th) {
        String name = n.getNameAsString();
        Node cur = th.getParentNode().orElse(null);
        while (cur != null) {
            if (cur instanceof LambdaExpr || cur instanceof MethodDeclaration || cur instanceof ConstructorDeclaration
                    || cur instanceof InitializerDeclaration || cur instanceof ClassOrInterfaceDeclaration
                    || cur instanceof EnumConstantDeclaration || cur instanceof EnumDeclaration) return null;
            if (cur instanceof ObjectCreationExpr oc && oc.getAnonymousClassBody().isPresent()) return null;
            if (cur instanceof CatchClause cc && cc.getParameter().getNameAsString().equals(name)) {
                ResolvedValueDeclaration rv = safe(n::resolve);
                if (rv == null || !Boolean.TRUE.equals(safe(rv::isParameter))) return null;
                return List.of(line(cc.getBody()), endLine(cc.getBody()));
            }
            cur = cur.getParentNode().orElse(null);
        }
        return null;
    }

    // -- blocking waits -------------------------------------------------------------------------------------
    /** A blocking row for a call on the call path, or none. The solver's declaring type first: a resolved
     *  non-table type is omitted, fail-open — the verb list never backstops a resolution. Else the receiver's
     *  declared type; else, on a receiver that does not resolve, the name fallback. */
    private void blockingCall(MethodCallExpr mc, Ctx c, Expression scope, int ln, Set<String> held) {
        String name = mc.getNameAsString();
        int arity = mc.getArguments().size();
        ResolvedMethodDeclaration rm = safe(mc::resolve);
        String decl = rm == null ? null : safe(() -> qname(rm.declaringType()));
        if (decl != null) {
            blockingTyped(c, ln, mc, name, arity, decl, held);
            return;
        }
        String t = (scope == null || scope instanceof ThisExpr || scope instanceof SuperExpr) ? c.cls
                : typeOf(scope, c);
        if (t == null || (!m.classes.containsKey(t) && !t.contains("."))) {
            if (WAIT_VERBS.contains(name)) blockingRow(c, ln, mc, name, "?", false, "name", held);
            return;
        }
        if (m.classes.containsKey(t)) return;   // a project type: affirmatively not a v0 wait
        blockingTyped(c, ln, mc, name, arity, t, held);
    }

    /** A blocking row where the receiver's type, or a supertype of it, is a table type with the method
     *  (a {@code CompletableFuture.get} is a {@code Future.get}); otherwise omitted. */
    private void blockingTyped(Ctx c, int ln, MethodCallExpr mc, String name, int arity, String type,
                               Set<String> held) {
        for (String cand : withSupertypes(type)) {
            if (!BLOCKING_OPS.getOrDefault(cand, Set.of()).contains(name)) continue;
            Boolean timeout = blockingTimeout(cand, name, arity);
            if (timeout == null) return;   // a never-waiting arity (bare tryAcquire): no row
            String op = cand.equals("java.util.concurrent.BlockingQueue") ? "queue-" + name : name;
            blockingRow(c, ln, mc, op, cand.substring(cand.lastIndexOf('.') + 1), timeout, "type", held);
            return;
        }
    }

    /** Whether the matched overload takes a timeout; null when the arity never waits (no row). */
    private static Boolean blockingTimeout(String type, String name, int arity) {
        return switch (name) {
            case "tryAcquire" -> arity == 2 ? Boolean.TRUE : null;
            case "awaitTermination", "sleep", "awaitNanos", "awaitUntil", "parkNanos", "parkUntil" -> Boolean.TRUE;
            case "get", "await" -> arity == 2 ? Boolean.TRUE : Boolean.FALSE;
            case "join" -> "java.lang.Thread".equals(type) && arity > 0 ? Boolean.TRUE : Boolean.FALSE;
            case "wait" -> arity > 0 ? Boolean.TRUE : Boolean.FALSE;
            case "exchange" -> arity > 1 ? Boolean.TRUE : Boolean.FALSE;
            default -> Boolean.FALSE;
        };
    }

    /** A blocking row on the lock path: lock verbs emit no call row, so the wait is recorded here, at the
     *  early-return site. {@code lock} and {@code lockInterruptibly} always wait; timed {@code tryLock} waits;
     *  bare {@code tryLock} and {@code unlock} never do. */
    private void blockingLock(MethodCallExpr mc, Ctx c, int ln, Set<String> held) {
        String name = mc.getNameAsString();
        Boolean timeout = switch (name) {
            case "lock", "lockInterruptibly" -> Boolean.FALSE;
            case "tryLock" -> mc.getArguments().size() == 2 ? Boolean.TRUE : null;
            default -> null;
        };
        if (timeout == null) return;
        Expression scope = mc.getScope().orElse(null);
        ResolvedMethodDeclaration rm = safe(mc::resolve);
        String decl = rm == null ? null : safe(() -> qname(rm.declaringType()));
        String t = decl != null ? decl : (scope == null ? null : typeOf(scope, c));
        boolean typed = t != null && t.startsWith("java.util.concurrent.locks.");
        blockingRow(c, ln, mc, name, typed ? "Lock" : "?", timeout, typed ? "type" : "name", held);
    }

    private void blockingRow(Ctx c, int ln, MethodCallExpr mc, String op, String on, boolean timeout,
                             String confidence, Set<String> held) {
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("line", ln);
        String t = mc.toString().replaceAll("\\s+", " ");
        r.put("call", t.length() > 120 ? t.substring(0, 120) : t);
        r.put("op", op);
        r.put("on", on);
        r.put("timeout", timeout);
        r.put("waits_on", new ArrayList<>());
        r.put("locks", new ArrayList<>(new TreeSet<>(held)));
        r.put("confidence", confidence);
        c.fn.blocking.add(r);
    }

    /** The type and its supertypes, superclass chain first (deterministic: reflection declaration order). */
    private static List<String> withSupertypes(String type) {
        List<String> out = new ArrayList<>(List.of(type));
        Class<?> k = loadJdk(type);
        if (k == null) return out;
        Set<String> seen = new HashSet<>(Set.of(type));
        List<Class<?>> work = new ArrayList<>();
        if (k.getSuperclass() != null) work.add(k.getSuperclass());
        work.addAll(List.of(k.getInterfaces()));
        while (!work.isEmpty()) {
            Class<?> x = work.remove(0);
            if (!seen.add(x.getName().replace('$', '.'))) continue;
            out.add(x.getName().replace('$', '.'));
            if (x.getSuperclass() != null) work.add(x.getSuperclass());
            work.addAll(List.of(x.getInterfaces()));
        }
        return out;
    }

    // -- locks ------------------------------------------------------------------------------------------------
    /** The lock a lock()/unlock()/tryLock()/lockInterruptibly() call is on, or null when it is not one. */
    private String lockKey(MethodCallExpr mc, Ctx c) {
        String n = mc.getNameAsString();
        if (!(n.equals("lock") || n.equals("unlock") || n.equals("tryLock") || n.equals("lockInterruptibly"))) return null;
        Expression sc = mc.getScope().orElse(null);
        if (sc == null) return null;
        if (sc instanceof MethodCallExpr inner && (inner.getNameAsString().equals("readLock")
                || inner.getNameAsString().equals("writeLock")) && inner.getScope().isPresent()) {
            FieldRef f = fieldOf(inner.getScope().get(), c);
            return f != null ? f.key() : "monitor:" + inner.getScope().get();
        }
        FieldRef f = fieldOf(sc, c);
        String type = f != null && f.info() != null ? f.info().type : typeOf(sc, c);
        boolean lockType = type != null && type.startsWith("java.util.concurrent.locks.");
        boolean lockName = sc.toString().toLowerCase().contains("lock");
        if (!lockType && !lockName) return null;
        if (f == null && sc instanceof NameExpr local) {
            String k = localLockField(local, c);     // a local holding a lock field or its read/write lock
            if (k != null) return k;
        }
        return f != null ? f.key() : "monitor:" + sc;
    }

    /** The local or parameter a lock field is reached through ({@code from.lock.lock()}: {@code from}), else null. */
    private NameExpr lockBase(MethodCallExpr mc, Ctx c) {
        Expression sc = mc.getScope().orElse(null);
        if (sc instanceof MethodCallExpr inner && inner.getScope().isPresent()) sc = inner.getScope().get();
        return sc instanceof FieldAccessExpr fa && fa.getScope() instanceof NameExpr b && c.locals.contains(b.getNameAsString())
                ? b : null;
    }

    /** The lock field every assignment of local ``v`` in its enclosing callable names (``v = f``,
     *  ``v = f.readLock()``, ``v = f.writeLock()``), when they all name one field; else null. */
    private String localLockField(NameExpr v, Ctx c) {
        return localFieldKey(v, c, true);
    }

    /** How a stored value is made: {@code new:<project class>@<file>:<line>:<col>}, {@code call:<project function>}, {@code null} for
     *  a literal, else {@code ?} (a parameter, a library call or object, any other expression). */
    private String valueKind(Expression e, Ctx c) {
        while (e instanceof com.github.javaparser.ast.expr.EnclosedExpr en) e = en.getInner();
        while (e instanceof com.github.javaparser.ast.expr.CastExpr ce) e = ce.getExpression();
        if (e instanceof com.github.javaparser.ast.expr.LiteralExpr) return "null";
        if (e instanceof ThisExpr t) {                    // this, or C.this; an anonymous class's own this is unknown
            if (t.getTypeName().isPresent()) {
                String q = m.qualifyName(t.getTypeName().get().asString(), file, c.cls);
                return m.classes.containsKey(q) ? "self:" + q : "?";
            }
            return c.fn.q.contains("$anon@") ? "?" : "self:" + c.cls;   // a lambda's this is its creator's
        }
        if (e instanceof NameExpr n) {
            String p = paramKind(n, c);
            if (p != null) return p;
        }
        if (e instanceof ObjectCreationExpr oc && oc.getAnonymousClassBody().isEmpty()) {
            String t = Model.qualify(oc.getType());
            if (!m.classes.containsKey(t)) t = m.qualifyName(oc.getType().getNameWithScope(), file, c.cls);
            // an allocation site is its place in the source, as the Python facts' are (two `new C()` are two sites)
            return m.classes.containsKey(t) ? "new:" + t + "@" + file + ":" + line(oc) + ":"
                    + oc.getBegin().map(p -> p.column).orElse(0) : "libnew:" + t;     // a library object
        }
        if (e instanceof MethodCallExpr mc) {
            List<String> ts = new ArrayList<>();
            String[] rt = new String[1];
            String status = resolveCall(mc, c, mc.getScope().orElse(null), ts, rt, null);
            if ("proj".equals(status) && ts.size() == 1) return "call:" + ts.get(0);
            if ("ext".equals(status) && rt[0] != null) {
                // a library-typed call, with what its receiver is, so a view of a library object
                // (``TASK_MAP.entrySet().iterator()``) can be told from an element it returns (``ref.get()``)
                return "cha:" + rt[0] + "#" + mc.getNameAsString() + "@" + receiverKind(mc.getScope().orElse(null), c);
            }
            return "?";
        }
        return "?";
    }

    /** What a library call's receiver is: {@code field:<key>} for a field, {@code (<value kind>)} for a nested
     *  expression, else {@code ?}. */
    private String receiverKind(Expression sc, Ctx c) {
        if (sc == null) return "?";
        FieldRef f = fieldOf(sc, c);
        if (f != null) return "field:" + f.key();
        if (sc instanceof MethodCallExpr || sc instanceof ObjectCreationExpr) return "(" + valueKind(sc, c) + ")";
        if (sc instanceof NameExpr v && c.locals.contains(v.getNameAsString())) {
            Expression init = singleInit(v);
            if (init != null && resolving.add(c.fn.q + "#" + v.getNameAsString() + "@kind")) {
                try {
                    return "(" + valueKind(init, c) + ")";
                } finally {
                    resolving.remove(c.fn.q + "#" + v.getNameAsString() + "@kind");
                }
            }
        }
        return "?";
    }

    /** {@code param:<function>#<i>} when {@code n} names parameter i of the method or constructor walked as
     *  {@code c.fn} (not a lambda's, not an anonymous class's) and the parameter is never reassigned; else null. */
    private static String paramKind(NameExpr n, Ctx c) {
        Node scope = n;
        while (scope != null && !(scope instanceof com.github.javaparser.ast.body.CallableDeclaration<?>)
                && !(scope instanceof LambdaExpr)) {
            scope = scope.getParentNode().orElse(null);
        }
        if (!(scope instanceof com.github.javaparser.ast.body.CallableDeclaration<?> cd) || c.fn.q.contains("$anon@")
                || c.fn.q.contains("$lambda@") || insideAnon(n, cd)) {
            return null;
        }
        List<Parameter> ps = cd.getParameters();
        for (int i = 0; i < ps.size(); i++) {
            if (!ps.get(i).getNameAsString().equals(n.getNameAsString())) continue;
            for (AssignExpr a : cd.findAll(AssignExpr.class)) {
                if (a.getTarget() instanceof NameExpr t && t.getNameAsString().equals(n.getNameAsString())) return null;
            }
            return "param:" + c.fn.q + "#" + i;
        }
        return null;
    }

    /** Is {@code v} a name its nearest enclosing lambda neither takes nor declares? */
    private static boolean capturedName(NameExpr v) {
        Node scope = v;
        while (scope != null && !(scope instanceof com.github.javaparser.ast.body.CallableDeclaration<?>)
                && !(scope instanceof LambdaExpr)) {
            scope = scope.getParentNode().orElse(null);
        }
        return scope instanceof LambdaExpr le && !declares(le, v.getNameAsString());
    }

    /** Does the lambda take or declare {@code name} itself? */
    private static boolean declares(LambdaExpr le, String name) {
        return le.getParameters().stream().anyMatch(p -> p.getNameAsString().equals(name))
                || le.findAll(VariableDeclarator.class).stream().anyMatch(d -> d.getNameAsString().equals(name));
    }

    /** A lambda's captured variable that is parameter i of its enclosing method {@code fn}: {@code param:fn#i}. */
    private static String capturedParam(com.github.javaparser.ast.body.CallableDeclaration<?> cd, String name, String fn) {
        List<Parameter> ps = cd.getParameters();
        for (int i = 0; i < ps.size(); i++) {
            if (ps.get(i).getNameAsString().equals(name)) return "param:" + fn + "#" + i;
        }
        return null;
    }

    /** An argument's value kind: a field read is {@code field:<key>}; a non-parameter local with one initialiser
     *  takes its initialiser's kind; anything else is {@link #valueKind}'s. */
    private String argKind(Expression e, Ctx c) {
        while (e instanceof com.github.javaparser.ast.expr.EnclosedExpr en) e = en.getInner();
        if (e instanceof NameExpr n && c.locals.contains(n.getNameAsString()) && paramKind(n, c) == null) {
            if (capturedName(n)) {                              // a lambda's captured variable, as a receiver's
                Object vs = localRecv(n, c).get("values");
                return vs instanceof List<?> l && l.size() == 1 ? (String) l.get(0) : "?";
            }
            Expression init = singleInit(n);
            String key = c.fn.q + "#" + n.getNameAsString() + "@arg";
            if (init != null && resolving.add(key)) {
                try {
                    return argKind(init, c);
                } finally {
                    resolving.remove(key);
                }
            }
            return "?";
        }
        if (e instanceof NameExpr || e instanceof FieldAccessExpr) {
            FieldRef f = fieldOf(e, c);
            if (f != null) return "field:" + f.key();
        }
        return valueKind(e, c);
    }

    /** The initialiser of local ``v`` when it is not a parameter, has one declaration with an initialiser and no
     *  other assignment in the callable (or lambda) that encloses the use; else null. */
    private static Expression singleInit(NameExpr v) {
        String name = v.getNameAsString();
        Node scope = v;
        while (scope != null && !(scope instanceof com.github.javaparser.ast.body.CallableDeclaration<?>)
                && !(scope instanceof LambdaExpr)) {
            scope = scope.getParentNode().orElse(null);
        }
        if (scope == null) return null;
        List<Parameter> params = scope instanceof LambdaExpr le ? le.getParameters()
                : ((com.github.javaparser.ast.body.CallableDeclaration<?>) scope).getParameters();
        if (params.stream().anyMatch(p -> p.getNameAsString().equals(name))) return null;
        Expression init = null;
        int decls = 0;
        for (VariableDeclarator d : scope.findAll(VariableDeclarator.class)) {
            if (d.getNameAsString().equals(name)) {
                decls++;
                init = d.getInitializer().orElse(null);
            }
        }
        for (AssignExpr a : scope.findAll(AssignExpr.class)) {
            if (a.getTarget() instanceof NameExpr t && t.getNameAsString().equals(name)) return null;
        }
        return decls == 1 ? init : null;
    }

    /** The field every assignment of local ``v`` in its callable names (with {@code rwLocks}: also
     *  ``f.readLock()`` / ``f.writeLock()``), when they all name one field; else null. */
    /** A local receiver: its name, the value kind of each of its assignments ({@code ?} for a parameter), and
     *  whether it escapes: appears other than as a receiver, the target of its assignments, or a null test. */
    private Map<String, Object> localRecv(NameExpr v, Ctx c) {
        String name = v.getNameAsString();
        Node scope = v;
        while (scope != null && !(scope instanceof com.github.javaparser.ast.body.CallableDeclaration<?>)
                && !(scope instanceof LambdaExpr)) {
            scope = scope.getParentNode().orElse(null);
        }
        // a name the lambda neither declares nor takes is captured: look it up in the enclosing scope (through
        // further lambdas, never across an anonymous class's body)
        String capturedFrom = null;
        while (scope instanceof LambdaExpr le && !declares(le, name)) {
            Node up = scope.getParentNode().orElse(null);
            while (up != null && !(up instanceof com.github.javaparser.ast.body.CallableDeclaration<?>)
                    && !(up instanceof LambdaExpr)) {
                if (up instanceof ObjectCreationExpr oc && oc.getAnonymousClassBody().isPresent()) break;
                up = up.getParentNode().orElse(null);
            }
            if (up == null || up instanceof ObjectCreationExpr) break;
            scope = up;
            int at = c.fn.q.indexOf("$lambda@");
            capturedFrom = at > 0 ? c.fn.q.substring(0, at) : null;
        }
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("local", c.fn.q + "#" + name);
        List<String> values = new ArrayList<>();
        boolean escapes = scope == null;
        if (scope != null && resolving.add(c.fn.q + "#" + name + "@recv")) {
            try {
                List<Parameter> params = scope instanceof LambdaExpr le ? le.getParameters()
                        : ((com.github.javaparser.ast.body.CallableDeclaration<?>) scope).getParameters();
                if (params.stream().anyMatch(p -> p.getNameAsString().equals(name))) {
                    String pk = capturedFrom != null && scope instanceof com.github.javaparser.ast.body.CallableDeclaration<?> cd
                            ? capturedParam(cd, name, capturedFrom) : paramKind(v, c);
                    values.add(pk != null ? pk : "?");
                }
                for (VariableDeclarator d : scope.findAll(VariableDeclarator.class)) {
                    if (d.getNameAsString().equals(name)) values.add(d.getInitializer().map(e -> valueKind(e, c)).orElse("?"));
                }
                for (AssignExpr a : scope.findAll(AssignExpr.class)) {
                    if (a.getTarget() instanceof NameExpr t && t.getNameAsString().equals(name)) values.add(
                            a.getOperator() == AssignExpr.Operator.ASSIGN ? valueKind(a.getValue(), c) : "?");
                }
                for (NameExpr n : scope.findAll(NameExpr.class)) {
                    if (!n.getNameAsString().equals(name)) continue;
                    Node p = n.getParentNode().orElse(null);
                    boolean ok = (p instanceof MethodCallExpr mc && mc.getScope().filter(x -> x == n).isPresent())
                            || (p instanceof FieldAccessExpr fa && fa.getScope() == n)
                            || (p instanceof AssignExpr a && a.getTarget() == n)
                            || (p instanceof com.github.javaparser.ast.expr.BinaryExpr be
                                && (be.getOperator() == com.github.javaparser.ast.expr.BinaryExpr.Operator.EQUALS
                                    || be.getOperator() == com.github.javaparser.ast.expr.BinaryExpr.Operator.NOT_EQUALS)
                                && (be.getLeft() instanceof com.github.javaparser.ast.expr.NullLiteralExpr
                                    || be.getRight() instanceof com.github.javaparser.ast.expr.NullLiteralExpr));
                    if (!ok) escapes = true;
                }
            } finally {
                resolving.remove(c.fn.q + "#" + name + "@recv");
            }
        } else {
            escapes = true;
        }
        r.put("values", values);
        r.put("escapes", escapes);
        return r;
    }

    private final Set<String> resolving = new HashSet<>();     // locals being resolved: ``node = node.next`` loops

    private String localFieldKey(NameExpr v, Ctx c, boolean rwLocks) {
        String name = v.getNameAsString();
        if (!resolving.add(c.fn.q + "#" + name)) return null;
        try {
            return localFieldKeyOf(v, name, c, rwLocks);
        } finally {
            resolving.remove(c.fn.q + "#" + name);
        }
    }

    private String localFieldKeyOf(NameExpr v, String name, Ctx c, boolean rwLocks) {
        if (!c.locals.contains(name)) return null;
        Node scope = v;
        while (scope != null && !(scope instanceof com.github.javaparser.ast.body.CallableDeclaration<?>)
                && !(scope instanceof LambdaExpr)) {
            scope = scope.getParentNode().orElse(null);
        }
        if (scope == null) return null;
        List<Expression> values = new ArrayList<>();
        for (VariableDeclarator d : scope.findAll(VariableDeclarator.class)) {
            if (d.getNameAsString().equals(name)) {
                if (d.getInitializer().isEmpty()) continue;
                values.add(d.getInitializer().get());
            }
        }
        for (AssignExpr a : scope.findAll(AssignExpr.class)) {
            if (a.getTarget() instanceof NameExpr t && t.getNameAsString().equals(name)) values.add(a.getValue());
        }
        String key = null;
        for (Expression e : values) {
            Expression base = e;
            if (rwLocks && e instanceof MethodCallExpr mc && (mc.getNameAsString().equals("readLock")
                    || mc.getNameAsString().equals("writeLock")) && mc.getScope().isPresent() && mc.getArguments().isEmpty()) {
                base = mc.getScope().get();
            }
            FieldRef f = fieldOf(base, c);
            if (f == null || (key != null && !key.equals(f.key()))) return null;
            key = f.key();
        }
        return key;
    }

    private String syncKey(Expression e, Ctx c) {
        if (e instanceof ThisExpr) return monitor(c.cls, false);
        if (e instanceof ClassExpr ce) {
            String t = safe(() -> ce.getType().resolve().describe());
            return "monitor:" + (t != null ? t : ce.getTypeAsString()) + ".class";
        }
        FieldRef f = fieldOf(e, c);
        return f != null ? f.key() : "monitor:" + e;
    }

    // -- fields -------------------------------------------------------------------------------------------------
    /** The project field an expression names (a simple name, {@code this.f}, {@code x.f}, {@code C.f}), or null for
     *  a local, a parameter, a library field, or anything unresolved. */
    private FieldRef fieldOf(Expression e, Ctx c) {
        String name;
        Expression scope = null;
        if (e instanceof NameExpr n) {
            name = n.getNameAsString();
            if (c.locals.contains(name)) return null;
        } else if (e instanceof FieldAccessExpr fa) {
            name = fa.getNameAsString();
            scope = fa.getScope();
        } else {
            return null;
        }
        String decl = null;
        ResolvedValueDeclaration rv = e instanceof NameExpr n2 ? safe(n2::resolve) : safe(((FieldAccessExpr) e)::resolve);
        if (rv != null) {
            if (!Boolean.TRUE.equals(safe(rv::isField))) return null;
            decl = safe(() -> rv.asField().declaringType().getQualifiedName());
        }
        if (decl == null) {
            // the solver failed: the enclosing class chain and its project bases, by name
            if (scope == null || scope instanceof ThisExpr || scope instanceof SuperExpr) {
                for (String k = c.cls; k != null && decl == null; k = scope == null ? outer(k) : null) {
                    decl = declaring(k, name);
                }
            } else if (scope instanceof NameExpr sn && !c.locals.contains(sn.getNameAsString())
                    && Character.isUpperCase(sn.getNameAsString().charAt(0))) {
                String q = m.qualifyName(sn.getNameAsString(), file, c.cls);
                if (m.classes.containsKey(q)) decl = declaring(q, name);
            } else if (scope instanceof NameExpr sn2 && c.locals.contains(sn2.getNameAsString())) {
                String t = localType(sn2, c);
                if (t != null && m.classes.containsKey(t)) decl = declaring(t, name);
            }
        }
        if (decl == null || !m.classes.containsKey(decl)) return null;
        Model.FieldInfo fi = m.classes.get(decl).fields.get(name);
        if (fi == null) return null;
        Object recv;
        if (fi.isStatic) {
            recv = "?";
        } else if (scope == null || scope instanceof ThisExpr || scope instanceof SuperExpr) {
            recv = decl.equals(c.cls) || isBase(decl, c.cls) ? "self" : "?";
        } else {
            FieldRef owner = fieldOf(scope, c);
            String bound = owner == null && scope instanceof NameExpr local ? localFieldKey(local, c, false) : null;
            recv = owner != null ? List.of(owner.key()) : bound != null ? List.of(bound)
                    : scope instanceof NameExpr l2 && c.locals.contains(l2.getNameAsString()) ? localRecv(l2, c) : "?";
            // a receiver that names one object for the whole callable (an effectively final local, or a final
            // field) is guarded by its own monitor when it is the lock held
            if (recv instanceof Map<?, ?> lr && lr.get("values") instanceof List<?> vs && vs.size() == 1
                    && scope instanceof NameExpr l3) {
                String t = localType(l3, c);
                return new FieldRef(decl + "." + name, decl, fi, recv, "monitor:" + l3.getNameAsString(),
                        monitor(ownClass(t, decl), false));
            }
            if (owner != null && owner.info() != null && owner.info().isFinal) {
                return new FieldRef(decl + "." + name, decl, fi, recv, owner.key(),
                        monitor(ownClass(owner.info().type, decl), false));
            }
        }
        return new FieldRef(decl + "." + name, decl, fi, recv);
    }

    /** The class whose monitor a receiver of declared type {@code type} is: that type when it is a project class
     *  (generic arguments dropped), else the field's declaring class. */
    private String ownClass(String type, String decl) {
        String t = type == null ? null : type.replaceAll("<.*", "").trim();
        return t != null && m.classes.containsKey(t) ? t : decl;
    }

    private String declaring(String cls, String name) {
        Set<String> seen = new HashSet<>();
        List<String> work = new ArrayList<>(List.of(cls));
        while (!work.isEmpty()) {
            String k = work.remove(0);
            if (!seen.add(k)) continue;
            Model.ClassInfo ci = m.classes.get(k);
            if (ci == null) continue;
            if (ci.fields.containsKey(name)) return k;
            work.addAll(ci.bases);
        }
        return null;
    }

    private boolean isBase(String base, String cls) {
        return declaringChain(cls).contains(base);
    }

    private Set<String> declaringChain(String cls) {
        Set<String> seen = new HashSet<>();
        List<String> work = new ArrayList<>(List.of(cls));
        while (!work.isEmpty()) {
            String k = work.remove(0);
            if (!seen.add(k)) continue;
            Model.ClassInfo ci = m.classes.get(k);
            if (ci != null) work.addAll(ci.bases);
        }
        return seen;
    }

    private static String simple(String type) {
        return type.substring(type.lastIndexOf('.') + 1);
    }

    private static boolean isContainer(Model.FieldInfo fi) {
        if (fi == null || fi.type.isEmpty()) return false;
        String t = fi.type;
        if (t.startsWith("java.util.concurrent.atomic.")) return true;
        if (t.startsWith("java.util.concurrent.")) return !t.startsWith("java.util.concurrent.locks.");
        if (t.equals("java.lang.ThreadLocal") || t.equals("java.lang.InheritableThreadLocal")) return true;
        return (t.startsWith("java.util.") || !t.contains(".")) && COLLECTIONS.contains(simple(t));
    }

    private static final java.util.regex.Pattern SYNC_NEW = java.util.regex.Pattern.compile(
            "^new\\s+(java\\.util\\.concurrent\\.)?(Concurrent\\w+|CopyOnWrite\\w+|\\w*BlockingQueue|\\w*BlockingDeque|"
            + "DelayQueue|SynchronousQueue|LinkedTransferQueue|Vector|Hashtable|Stack)\\b|^Collections\\.synchronized\\w+\\("
            // library factories of concurrent collections (Guava, and the JDK's own)
            + "|^(com\\.google\\.common\\.collect\\.)?(Maps\\.newConcurrentMap|Sets\\.newConcurrentHashSet"
            + "|Lists\\.newCopyOnWriteArrayList|Queues\\.new(LinkedBlockingQueue|ArrayBlockingQueue|PriorityBlockingQueue"
            + "|SynchronousQueue|ConcurrentLinkedQueue|LinkedBlockingDeque))\\s*\\("
            + "|^new\\s+(com\\.google\\.common\\.collect\\.)?MapMaker\\(.*\\)\\.makeMap\\("
            + "|^(java\\.util\\.concurrent\\.)?ConcurrentHashMap\\.newKeySet\\s*\\("
            + "|^(java\\.util\\.)?Collections\\.newSetFromMap\\s*\\(\\s*new\\s+(java\\.util\\.concurrent\\.)?Concurrent");

    /** Internally synchronised: by the declared type, or when every value the class gives the field (its
     *  initialiser and its assignments) is a synchronised collection. */
    private static boolean isSyncType(Model.FieldInfo fi) {
        if (fi == null) return false;
        String t = fi.type;
        if (t.startsWith("java.util.concurrent.") || t.equals("java.lang.ThreadLocal")
                || t.equals("java.lang.InheritableThreadLocal") || SYNC_UTIL.contains(simple(t))) {
            return true;
        }
        List<String> values = new ArrayList<>(fi.assigned);
        if (!fi.init.isEmpty()) values.add(fi.init);
        return !values.isEmpty() && values.stream().allMatch(v -> SYNC_NEW.matcher(v.trim()).find());
    }

    private void access(Ctx c, FieldRef f, String rw, int line, String via, Set<String> held, boolean sync) {
        Model.FieldInfo fi = f.info();
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("state", f.key());
        r.put("rw", rw);
        r.put("line", line);
        r.put("via", via);
        Set<String> h = new TreeSet<>(held);
        if (f.guardBy() != null && held.contains(f.guardBy())) h.add(f.guard());     // its own object's monitor
        r.put("held", new ArrayList<>(h));
        r.put("recv", f.recv());
        r.put("sync", sync);
        r.put("volatile", fi != null && fi.isVolatile);
        r.put("final", fi != null && fi.isFinal && via.equals("attribute"));
        r.put("static", fi != null && fi.isStatic);
        boolean construction = (c.ctor && "self".equals(f.recv()) && fi != null && !fi.isStatic)
                || (c.clinit && fi != null && fi.isStatic && f.decl().equals(c.cls));
        r.put("construction", construction);
        if (rw.equals("write") && via.equals("attribute")) r.put("value", c.storing == null ? "?" : c.storing);
        c.fn.accesses.add(r);
        if (c.overload != null && c.ownBody) {
            Model.Fn o = m.overloadRows.get(c.overload);
            if (o != null) o.accesses.add(r);
        }
    }

    private void call(Ctx c, int line, List<String> targets, String status, String text, Set<String> held,
                      Object recv, boolean arg) {
        call(c, line, targets, status, text, held, recv, arg, null, null);
    }

    private void call(Ctx c, int line, List<String> targets, String status, String text, Set<String> held,
                      Object recv, boolean arg, String rtype, String qtarget) {
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("rtype", rtype);
        r.put("line", line);
        r.put("targets", new ArrayList<>(new TreeSet<>(targets)));
        r.put("qtarget", qtarget);
        r.put("status", status);
        String t = text.replaceAll("\\s+", " ");
        r.put("text", t.length() > 120 ? t.substring(0, 120) : t);
        r.put("held", new ArrayList<>(new TreeSet<>(held)));
        r.put("recv", recv);
        r.put("arg", arg);
        c.fn.calls.add(r);
        if (c.overload != null && c.ownBody) {
            Model.Fn o = m.overloadRows.get(c.overload);
            if (o != null) o.calls.add(r);
        }
        switch (status) {
            case "proj", "arg" -> m.resolvedCalls++;
            case "ext" -> m.externalCalls++;
            default -> m.unresolvedCalls++;
        }
    }
}
