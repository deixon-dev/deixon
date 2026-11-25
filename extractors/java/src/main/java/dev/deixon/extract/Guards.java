package dev.deixon.extract;

import com.github.javaparser.ast.Node;
import com.github.javaparser.ast.body.CallableDeclaration;
import com.github.javaparser.ast.body.VariableDeclarator;
import com.github.javaparser.ast.expr.AssignExpr;
import com.github.javaparser.ast.expr.ConditionalExpr;
import com.github.javaparser.ast.expr.Expression;
import com.github.javaparser.ast.expr.FieldAccessExpr;
import com.github.javaparser.ast.expr.LambdaExpr;
import com.github.javaparser.ast.expr.MethodCallExpr;
import com.github.javaparser.ast.expr.NameExpr;
import com.github.javaparser.ast.expr.ThisExpr;
import com.github.javaparser.ast.expr.UnaryExpr;
import com.github.javaparser.ast.stmt.BlockStmt;
import com.github.javaparser.ast.stmt.BreakStmt;
import com.github.javaparser.ast.stmt.CatchClause;
import com.github.javaparser.ast.stmt.ContinueStmt;
import com.github.javaparser.ast.stmt.DoStmt;
import com.github.javaparser.ast.stmt.ForEachStmt;
import com.github.javaparser.ast.stmt.ForStmt;
import com.github.javaparser.ast.stmt.IfStmt;
import com.github.javaparser.ast.stmt.ReturnStmt;
import com.github.javaparser.ast.stmt.Statement;
import com.github.javaparser.ast.stmt.SwitchEntry;
import com.github.javaparser.ast.stmt.SwitchStmt;
import com.github.javaparser.ast.stmt.ThrowStmt;
import com.github.javaparser.ast.stmt.WhileStmt;
import com.github.javaparser.ast.CompilationUnit;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * A file's path guards and local definitions, as rows of the raw
 * document's {@code guards} and {@code defs} keys (plus {@code params}, {@code args} and {@code returns}).
 * Read per file, after the walker; no existing row changes.
 *
 * <p>A guard row is a test and the lines it governs ({@code gov}): an if's then-part (polarity true) and else-part
 * (false; an else-if chain is an else and an inner if), a while body, a for or for-each body, a ternary's arms on
 * lines of their own, a switch entry's statements, and an early exit (an if with no else whose then-part ends in
 * return, throw, continue or break), which governs the rest of its block negated. A do body, try, catch, finally and
 * synchronized blocks are not guards.
 *
 * <p>A def row is an assignment, a compound assignment, an increment or decrement, or an initialised local: the
 * target's names, what its value reads and calls, and whether it is straight-line in its function or lambda (not
 * inside a branch, loop, switch or catch).
 */
final class Guards {
    final List<Map<String, Object>> guards = new ArrayList<>();
    final List<Map<String, Object>> defs = new ArrayList<>();
    /** Each method's, constructor's and lambda's range and parameter names, in order. */
    final List<Map<String, Object>> params = new ArrayList<>();
    /** Each method call's line (its name's), method name, and per argument what it reads and calls. */
    final List<Map<String, Object>> args = new ArrayList<>();
    /** Each return with a value: its line, and what the value reads and calls. */
    final List<Map<String, Object>> returns = new ArrayList<>();

    static int line(Node n) {
        return n.getRange().map(r -> r.begin.line).orElse(0);
    }

    static int end(Node n) {
        return n.getRange().map(r -> r.end.line).orElse(0);
    }

    void run(CompilationUnit cu) {
        cu.walk(Node.TreeTraversal.PREORDER, n -> {
            if (n instanceof IfStmt s) {
                guard("if", true, s.getCondition(), s.getThenStmt());
                s.getElseStmt().ifPresent(e -> guard("else", false, s.getCondition(), e));
            } else if (n instanceof WhileStmt s) {
                guard("while", true, s.getCondition(), s.getBody());
            } else if (n instanceof ForStmt s) {
                s.getCompare().ifPresent(c -> guard("for", true, c, s.getBody()));
            } else if (n instanceof ForEachStmt s) {
                guard("for", true, s.getIterable(), s.getBody());
            } else if (n instanceof ConditionalExpr s) {
                if (line(s.getThenExpr()) > end(s.getCondition())) guard("ternary", true, s.getCondition(), s.getThenExpr());
                if (line(s.getElseExpr()) > end(s.getCondition())) guard("ternary", false, s.getCondition(), s.getElseExpr());
            } else if (n instanceof SwitchStmt s) {
                for (SwitchEntry en : s.getEntries()) {
                    if (en.getStatements().isEmpty()) continue;
                    Map<String, Object> r = row(en.getLabels().isEmpty() ? "default" : en.getLabels().toString(),
                            "match", true, line(en), line(en), line(en.getStatements().get(0)),
                            end(en.getStatements().get(en.getStatements().size() - 1)));
                    r.put("reads", reads(s.getSelector()));
                    r.put("calls", calls(s.getSelector()));
                    guards.add(r);
                }
            } else if (n instanceof BlockStmt b) {
                List<Statement> ss = b.getStatements();
                for (int i = 0; i + 1 < ss.size(); i++) {
                    if (ss.get(i) instanceof IfStmt s && s.getElseStmt().isEmpty() && leaves(s.getThenStmt())) {
                        guards.add(withExpr(row(s.getCondition().toString(), "exit", false, line(s.getCondition()),
                                end(s.getCondition()), line(ss.get(i + 1)), end(ss.get(ss.size() - 1))), s.getCondition()));
                    }
                }
            }
            if (n instanceof CallableDeclaration<?> cd) {
                param(cd, cd.getParameters().stream().map(x -> x.getNameAsString()).toList());
            } else if (n instanceof LambdaExpr le) {
                param(le, le.getParameters().stream().map(x -> x.getNameAsString()).toList());
            } else if (n instanceof MethodCallExpr mc) {
                Map<String, Object> r = new LinkedHashMap<>();
                r.put("line", line(mc.getName()));
                r.put("method", mc.getNameAsString());
                List<Map<String, Object>> as = new ArrayList<>();
                for (Expression a : mc.getArguments()) {
                    Map<String, Object> x = new LinkedHashMap<>();
                    x.put("reads", reads(a));
                    x.put("calls", calls(a));
                    as.add(x);
                }
                r.put("args", as);
                args.add(r);
            } else if (n instanceof ReturnStmt rs && rs.getExpression().isPresent()) {
                Map<String, Object> r = new LinkedHashMap<>();
                r.put("line", line(rs));
                r.put("reads", reads(rs.getExpression().get()));
                r.put("calls", calls(rs.getExpression().get()));
                returns.add(r);
            }
            if (n instanceof AssignExpr a) {
                Map<String, Object> d = def(a, List.of(target(a.getTarget())), a.getValue());
                if (a.getOperator() != AssignExpr.Operator.ASSIGN) addRead(d, target(a.getTarget()));
            } else if (n instanceof VariableDeclarator v && v.getInitializer().isPresent()) {
                def(v, List.of(v.getNameAsString()), v.getInitializer().get());
            } else if (n instanceof UnaryExpr u && isStep(u.getOperator())) {
                Map<String, Object> d = def(u, List.of(target(u.getExpression())), null);
                addRead(d, target(u.getExpression()));
            }
        });
    }

    private static boolean isStep(UnaryExpr.Operator op) {
        return op == UnaryExpr.Operator.PREFIX_INCREMENT || op == UnaryExpr.Operator.PREFIX_DECREMENT
                || op == UnaryExpr.Operator.POSTFIX_INCREMENT || op == UnaryExpr.Operator.POSTFIX_DECREMENT;
    }

    private static boolean leaves(Statement s) {
        Statement last = s;
        if (s instanceof BlockStmt b) {
            if (b.getStatements().isEmpty()) return false;
            last = b.getStatements().get(b.getStatements().size() - 1);
        }
        return last instanceof ReturnStmt || last instanceof ThrowStmt || last instanceof ContinueStmt
                || last instanceof BreakStmt;
    }

    private Map<String, Object> row(String text, String kind, boolean polarity, int line, int end, int from, int to) {
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("kind", kind);
        r.put("polarity", polarity);
        r.put("line", line);
        r.put("end", end);
        r.put("gov", List.of(from, to));
        r.put("text", text);
        return r;
    }

    private static Map<String, Object> withExpr(Map<String, Object> r, Expression test) {
        r.put("reads", reads(test));
        r.put("calls", calls(test));
        return r;
    }

    private void guard(String kind, boolean polarity, Expression test, Node governed) {
        // the governed lines start after the test: a block opened on the test's line does not guard the test itself
        int from = Math.max(line(governed), end(test) + 1);
        if (from > end(governed)) return;            // a one-line `if (c) x = 1;`: no line of its own to govern
        guards.add(withExpr(row(test.toString(), kind, polarity, line(test), end(test), from, end(governed)), test));
    }

    static String target(Expression e) {
        if (e instanceof NameExpr n) return n.getNameAsString();
        if (e instanceof FieldAccessExpr f) {
            return (f.getScope() instanceof ThisExpr ? "this." : f.getScope().toString() + ".") + f.getNameAsString();
        }
        return e.toString();
    }

    static List<String> reads(Node e) {
        List<String> out = new ArrayList<>();
        e.walk(Node.TreeTraversal.PREORDER, n -> {
            String r = null;
            if (n instanceof FieldAccessExpr f && !(f.getParentNode().orElse(null) instanceof FieldAccessExpr)) {
                r = target(f);
            } else if (n instanceof NameExpr x && !(x.getParentNode().orElse(null) instanceof FieldAccessExpr)) {
                r = x.getNameAsString();
            }
            if (r != null && !out.contains(r)) out.add(r);
        });
        return out;
    }

    static List<String> calls(Node e) {
        List<String> out = new ArrayList<>();
        e.walk(Node.TreeTraversal.PREORDER, n -> {
            if (n instanceof MethodCallExpr mc) {
                String c = mc.getScope().map(s -> s.toString() + ".").orElse("") + mc.getNameAsString();
                if (!out.contains(c)) out.add(c);
            }
        });
        return out;
    }

    private static void addRead(Map<String, Object> d, String name) {
        @SuppressWarnings("unchecked") List<String> rs = (List<String>) d.get("reads");
        if (!rs.contains(name)) rs.add(0, name);
    }

    private void param(Node at, List<String> names) {
        Map<String, Object> r = new LinkedHashMap<>();
        r.put("line", line(at));
        r.put("end", end(at));
        r.put("names", names);
        params.add(r);
    }

    private Map<String, Object> def(Node at, List<String> names, Expression value) {
        Map<String, Object> d = new LinkedHashMap<>();
        d.put("line", line(at));
        d.put("names", names);
        d.put("reads", value == null ? new ArrayList<String>() : reads(value));
        d.put("calls", value == null ? new ArrayList<String>() : calls(value));
        d.put("straight", straight(at));
        defs.add(d);
        return d;
    }

    /** Not inside a branch, loop, switch or catch of its own function or lambda. */
    private static boolean straight(Node at) {
        Node n = at;
        while (n.getParentNode().isPresent()) {
            Node p = n.getParentNode().get();
            if (p instanceof CallableDeclaration || p instanceof LambdaExpr) return true;
            if (p instanceof IfStmt || p instanceof WhileStmt || p instanceof ForStmt || p instanceof ForEachStmt
                    || p instanceof DoStmt || p instanceof SwitchEntry || p instanceof CatchClause
                    || p instanceof ConditionalExpr) {
                if (!(p instanceof IfStmt is && is.getCondition() == n)) return false;
            }
            n = p;
        }
        return true;
    }
}
