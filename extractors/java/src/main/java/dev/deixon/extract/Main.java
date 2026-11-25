package dev.deixon.extract;

import com.github.javaparser.JavaParser;
import com.github.javaparser.ParseResult;
import com.github.javaparser.ParserConfiguration;
import com.github.javaparser.ast.CompilationUnit;
import com.github.javaparser.ast.ImportDeclaration;
import com.github.javaparser.symbolsolver.JavaSymbolSolver;
import com.github.javaparser.symbolsolver.resolution.typesolvers.CombinedTypeSolver;
import com.github.javaparser.symbolsolver.resolution.typesolvers.JavaParserTypeSolver;
import com.github.javaparser.symbolsolver.resolution.typesolvers.ReflectionTypeSolver;

import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.stream.Stream;

/**
 * deixon's Java extractor (code mode).
 *
 * <pre>java -jar dx-java-extract.jar &lt;root&gt;</pre>
 *
 * writes the raw layer of the dxfacts contract (dxfacts-raw v1) for every {@code .java} file under the root to stdout:
 * files, classes with their fields, functions with their calls, accesses and lock acquisitions, and context
 * starts. Everything is sorted, so two runs over one tree give identical bytes. Directories named {@code test} or
 * {@code tests}, and {@code target}, {@code build} and dot-directories, are left out.
 */
public final class Main {
    static final int RAW_VERSION = 2;   // +contracts (stated thread-safety contracts)

    public static void main(String[] args) throws IOException {
        if (args.length != 1) {
            System.err.println("usage: java -jar dx-java-extract.jar <root>");
            System.exit(2);
        }
        Path root = Path.of(args[0]).toAbsolutePath().normalize();
        Map<String, Object> out = extract(root);
        PrintStream ps = new PrintStream(System.out, false, StandardCharsets.UTF_8);
        ps.println(Json.write(out));
        ps.flush();
    }

    static Map<String, Object> extract(Path root) throws IOException {
        List<Path> files = javaFiles(root);
        // source roots: each file's path minus its package directories
        JavaParser plain = new JavaParser(new ParserConfiguration()
                .setLanguageLevel(ParserConfiguration.LanguageLevel.JAVA_21));
        Map<Path, String> packages = new TreeMap<>();
        Set<Path> sourceRoots = new LinkedHashSet<>();
        for (Path f : files) {
            String pkg = "";
            try {
                ParseResult<CompilationUnit> r = plain.parse(f);
                if (r.getResult().isPresent()) {
                    pkg = r.getResult().get().getPackageDeclaration().map(p -> p.getNameAsString()).orElse("");
                }
            } catch (Exception e) {
                // unparsable: reported below
            }
            packages.put(f, pkg);
            Path dir = f.getParent();
            for (String part : pkg.isEmpty() ? new String[0] : pkg.split("\\.")) {
                if (dir != null && dir.getFileName() != null && dir.getFileName().toString().equals(part)) {
                    dir = dir.getParent();
                }
            }
            if (dir != null) sourceRoots.add(dir);
        }
        CombinedTypeSolver ts = new CombinedTypeSolver(new ReflectionTypeSolver(false));
        for (Path sr : sourceRoots) ts.add(new JavaParserTypeSolver(sr));
        JavaParser parser = new JavaParser(new ParserConfiguration()
                .setLanguageLevel(ParserConfiguration.LanguageLevel.JAVA_21)
                .setSymbolResolver(new JavaSymbolSolver(ts)));

        Model model = new Model(root);
        List<Map<String, Object>> fileRows = new ArrayList<>();
        Map<Path, CompilationUnit> units = new TreeMap<>();
        for (Path f : files) {
            String rel = root.relativize(f).toString().replace('\\', '/');
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("path", rel);
            row.put("package", packages.get(f));
            String error = null;
            try {
                ParseResult<CompilationUnit> r = parser.parse(f);
                if (r.getResult().isPresent() && r.isSuccessful()) {
                    units.put(f, r.getResult().get());
                } else {
                    error = r.getProblems().isEmpty() ? "parse failed" : r.getProblems().get(0).getMessage();
                }
            } catch (Exception e) {
                error = e.getClass().getSimpleName() + ": " + e.getMessage();
            }
            row.put("error", error);
            fileRows.add(row);
        }
        // pass 1: classes and fields, so that pass 2 can fall back on them when the solver cannot resolve
        for (Map.Entry<Path, CompilationUnit> e : units.entrySet()) {
            model.declare(root.relativize(e.getKey()).toString().replace('\\', '/'), e.getValue(),
                    Files.readString(e.getKey(), StandardCharsets.UTF_8));
        }
        model.normalize();
        // pass 2: functions, accesses, calls, starts
        Map<String, Object> guardRows = new TreeMap<>();
        Map<String, Object> defRows = new TreeMap<>();
        Map<String, Object> paramRows = new TreeMap<>();
        Map<String, Object> argRows = new TreeMap<>();
        Map<String, Object> returnRows = new TreeMap<>();
        for (Map.Entry<Path, CompilationUnit> e : units.entrySet()) {
            String rel = root.relativize(e.getKey()).toString().replace('\\', '/');
            new Walker(model, rel, e.getValue()).run();
            Guards g = new Guards();                       // path guards and local definitions, new keys only
            g.run(e.getValue());
            guardRows.put(rel, g.guards);
            defRows.put(rel, g.defs);
            paramRows.put(rel, g.params);
            argRows.put(rel, g.args);
            returnRows.put(rel, g.returns);
            List<String> imports = new ArrayList<>();
            for (ImportDeclaration im : e.getValue().getImports()) {
                imports.add((im.isStatic() ? "static " : "") + im.getNameAsString() + (im.isAsterisk() ? ".*" : ""));
            }
            model.imports.put(rel, imports);
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("dxfacts_raw", RAW_VERSION);
        out.put("language", "java");
        out.put("files", fileRows);
        out.put("classes", model.classRows());
        out.put("functions", model.functionRows());
        out.put("starts", model.starts);
        out.put("typed_args", model.typedArgs);
        out.put("imports", model.imports);
        Map<String, Object> calls = new LinkedHashMap<>();
        calls.put("resolved", model.resolvedCalls);
        calls.put("external", model.externalCalls);
        calls.put("unresolved", model.unresolvedCalls);
        out.put("calls", calls);
        out.put("contracts", model.contractRows());
        out.put("guards", guardRows);
        out.put("defs", defRows);
        out.put("params", paramRows);
        out.put("args", argRows);
        out.put("returns", returnRows);
        return out;
    }

    static List<Path> javaFiles(Path root) throws IOException {
        List<Path> out = new ArrayList<>();
        try (Stream<Path> s = Files.walk(root)) {
            s.filter(p -> p.toString().endsWith(".java") && Files.isRegularFile(p))
                    .filter(p -> {
                        Path r = root.relativize(p);
                        for (Path part : r) {
                            String n = part.toString();
                            if (n.equals("test") || n.equals("tests") || n.equals("target") || n.equals("build")
                                    || (n.startsWith(".") && !n.equals("."))) {
                                return false;
                            }
                        }
                        return true;
                    })
                    .sorted()
                    .forEach(out::add);
        }
        return out;
    }
}
