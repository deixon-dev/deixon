package g;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

public class Node {
    private final Map<String, String> parentOf = new HashMap<>();
    private final Map<String, List<Node>> childrenOf = new HashMap<>();
    private List<Node> kids;
    @SuppressWarnings("rawtypes")
    private Map raw;
    private int depth;
    private String name;
    private List<? extends Number> weights;
}
