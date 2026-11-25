"""The server reading for Java trees."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.deploy.infer import propose

ACCEPT = """package srv;
import java.net.ServerSocket;
import java.net.Socket;
public class Main {
    public static void main(String[] args) throws Exception {
        ServerSocket ss = new ServerSocket(8080);
        while (true) {
            Socket s = ss.accept();
            %s
        }
    }
    static void handle(Socket s) { }
}
"""
HTTP = """package srv;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
public class Main {
    public static void main(String[] args) throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress(8080), 0);
        server.start();
    }
}
"""
SPRING = """package srv;
import org.springframework.boot.SpringApplication;
public class Main {
    public static void main(String[] args) {
        SpringApplication.run(Main.class, args);
    }
}
"""
CLIENT = """package srv;
import java.net.Socket;
public class Main {
    public static void main(String[] args) throws Exception {
        Socket s = new Socket("localhost", 8080);
        s.close();
    }
}
"""
ARGS = """package srv;
public class Main {
    public static void main(String[] args) {
        int n = args.length;
        System.out.println(n);
    }
}
"""
SPAWN = ACCEPT.replace("%s", "new ProcessBuilder(\"worker\").start();")
VIA = """package srv;
import java.net.ServerSocket;
public class Main {
    public static void main(String[] args) throws Exception {
        new Main().serve();
    }
    void serve() throws Exception {
        ServerSocket ss = new ServerSocket(8080);
        while (true) {
            ss.accept().close();
        }
    }
}
"""
LIB = "package srv;\npublic class Lib {\n    int n;\n    public int get() { return n; }\n}\n"


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    (tmp_path / "pom.xml").write_text("<project><artifactId>a</artifactId><packaging>jar</packaging></project>\n")
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


M = "src/main/java/srv/Main.java"


@pytest.mark.parametrize("files, threads, processes", [
    ({M: ACCEPT.replace("%s", "handle(s);")}, "1", "1"),
    ({M: ACCEPT.replace("%s", "new Thread(() -> handle(s)).start();")}, "", "1"),
    ({M: HTTP}, "1", "1"),
    ({M: SPRING}, "", "1"),                                         # the framework runs its own threads
    ({M: SPAWN}, "1", ""),
    ({M: VIA}, "1", "1"),                                           # reached through a call, not in main itself
])
def test_a_java_entry_reaching_a_listening_call_proposes_a_server(tmp_path, files, threads, processes):
    models = propose(_tree(tmp_path, files), "svc")
    m = models["server"]
    assert m.language == "java" and m.get("instances") == "1"
    assert (m.get("threads"), m.get("processes")) == (threads, processes), (m.values["threads"], m.values["processes"])
    assert m.values["python_runtime"].status == "not-applicable"


@pytest.mark.parametrize("files", [
    {M: CLIENT},
    {M: ARGS},
    {"app-examples/src/main/java/srv/Main.java": ACCEPT.replace("%s", "handle(s);"),
     M: ARGS.replace("package srv;", "package srv2;")},       # a real main elsewhere, so the tree is extracted
])
def test_a_client_an_argument_parser_or_an_example_server_proposes_nothing(tmp_path, files):
    assert propose(_tree(tmp_path, files), "svc") == {}


def test_a_library_with_no_entry_point_is_not_extracted(tmp_path, monkeypatch):
    import deixon_engine.queries as queries
    made = []
    real = queries.JavaQueries
    monkeypatch.setattr(queries, "JavaQueries", lambda *a, **k: made.append(1) or real(*a, **k))
    assert propose(_tree(tmp_path, {"src/main/java/srv/Lib.java": LIB}), "svc") == {}
    assert made == []
