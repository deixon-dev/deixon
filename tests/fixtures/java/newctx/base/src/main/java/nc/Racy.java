package nc;

public class Racy {
    private int x;

    public void up() {
        int v = x;
        x = v + 1;
    }
}
