package t6;

/** Renders one line. A new Renderer is made for every request. */
class Renderer {
    private final StringBuilder buf = new StringBuilder();
    int length;

    String render(String text) {
        length = 0;
        length = length + text.length();
        return text + " (" + length + ")";
    }
}
