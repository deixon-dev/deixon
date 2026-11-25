// AlloyRunner: execute every command of an Alloy model through the Alloy 6.2 API and
// print one JSON object per command on stdout.
//
// Usage: java -cp alloy.jar:<dir> AlloyRunner <model.als>
//
// Each line: {"index","label","check","expects","sat","bitwidth","command",
//             "instance":{"sigs":{...},"fields":{...}}}   (instance only when sat)
// A parse or type error prints {"error": ...} and exits 1.
//
// Unsat cores are computed in Python by deletion over facts (alloy/core.py), not here:
// on 2026-10-04 Alloy 6.2's proof-based core returned empty for every setting tried,
// because its prover branch was never entered.
import edu.mit.csail.sdg.alloy4.A4Reporter;
import edu.mit.csail.sdg.alloy4.Err;
import edu.mit.csail.sdg.ast.Command;
import edu.mit.csail.sdg.ast.Sig;
import edu.mit.csail.sdg.parser.CompUtil;
import edu.mit.csail.sdg.translator.A4Options;
import edu.mit.csail.sdg.translator.A4Solution;
import edu.mit.csail.sdg.translator.A4Tuple;
import edu.mit.csail.sdg.translator.A4TupleSet;
import edu.mit.csail.sdg.translator.TranslateAlloyToKodkod;

import java.util.Map;

public final class AlloyRunner {

    private static String q(String s) {
        if (s == null) return "null";
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            switch (c) {
                case '"': b.append("\\\""); break;
                case '\\': b.append("\\\\"); break;
                case '\n': b.append("\\n"); break;
                case '\r': b.append("\\r"); break;
                case '\t': b.append("\\t"); break;
                default:
                    if (c < 0x20) b.append(String.format("\\u%04x", (int) c)); else b.append(c);
            }
        }
        return b.append('"').toString();
    }

    private static String tuples(A4TupleSet ts) {
        StringBuilder b = new StringBuilder("[");
        boolean first = true;
        for (A4Tuple t : ts) {
            if (!first) b.append(',');
            first = false;
            b.append('[');
            for (int i = 0; i < t.arity(); i++) {
                if (i > 0) b.append(',');
                b.append(q(t.atom(i)));
            }
            b.append(']');
        }
        return b.append(']').toString();
    }

    private static String instance(A4Solution sol) {
        StringBuilder sigs = new StringBuilder("{");
        StringBuilder fields = new StringBuilder("{");
        boolean fs = true, ff = true;
        for (Sig s : sol.getAllReachableSigs()) {
            if (s.builtin) continue;
            if (!fs) sigs.append(',');
            fs = false;
            sigs.append(q(s.label)).append(':').append(tuples(sol.eval(s)));
            for (Sig.Field f : s.getFields()) {
                if (!ff) fields.append(',');
                ff = false;
                fields.append(q(s.label + "." + f.label)).append(':').append(tuples(sol.eval(f)));
            }
        }
        return "{\"sigs\":" + sigs.append('}') + ",\"fields\":" + fields.append('}') + "}";
    }

    public static void main(String[] args) {
        if (args.length != 1) {
            System.out.println("{\"error\":\"usage: AlloyRunner <model.als>\"}");
            System.exit(2);
        }
        edu.mit.csail.sdg.ast.Module world;
        try {
            world = CompUtil.parseEverything_fromFile(A4Reporter.NOP, (Map<String, String>) null, args[0]);
        } catch (Err e) {
            String where = e.pos == null ? "" : (" at line " + e.pos.y + " col " + e.pos.x);
            System.out.println("{\"error\":" + q(e.msg + where) + "}");
            System.exit(1);
            return;
        }
        A4Options opt = new A4Options();
        opt.skolemDepth = 1;
        int i = 0;
        for (Command c : world.getAllCommands()) {
            StringBuilder line = new StringBuilder();
            line.append("{\"index\":").append(i).append(",\"label\":").append(q(c.label))
                .append(",\"check\":").append(c.check).append(",\"expects\":").append(c.expects)
                .append(",\"bitwidth\":").append(c.bitwidth).append(",\"command\":").append(q(c.toString()));
            try {
                A4Solution sol = TranslateAlloyToKodkod.execute_command(A4Reporter.NOP, world.getAllReachableSigs(), c, opt);
                line.append(",\"sat\":").append(sol.satisfiable());
                if (sol.satisfiable()) line.append(",\"instance\":").append(instance(sol));
            } catch (Err e) {
                line.append(",\"error\":").append(q(e.msg));
            }
            System.out.println(line.append('}'));
            i++;
        }
        System.exit(0);
    }
}
