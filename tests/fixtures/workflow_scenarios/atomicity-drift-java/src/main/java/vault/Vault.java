package vault;

class Vault {
  private int bal = 0;
  private boolean open = true;
  private static final int MAX = 2;

  void deposit() {
    if (bal < MAX) {
      bal += 1;
    }
  }

  void withdraw() {
    int n = this.bal;
    audit(n);
    if (this.bal > 0) {
      this.bal = n - 1;
    }
  }

  int query() {
    if (this.open) {
      return this.bal;
    }
    return -1;
  }

  void audit(int n) {
  }
}
