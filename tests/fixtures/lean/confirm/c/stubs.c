/* Seam plants for the committed Lean fixture (text-parsed, never compiled):
 * - lean_confirm_good: matches `goodExt (n : Nat) : Nat`;
 * - lean_confirm_arity: unary, but `arityExt` is binary;
 * - lean_confirm_dup: defined twice;
 * - lean_confirm_unused: no extern references it.
 * `lean_confirm_missing` has no stub anywhere.
 */
typedef struct lean_object lean_object;
typedef lean_object *lean_obj_arg, *lean_obj_res, *b_lean_obj_arg;

lean_obj_res lean_confirm_good(b_lean_obj_arg n) {
  return n;
}

lean_obj_res lean_confirm_arity(b_lean_obj_arg a) {
  return a;
}

int lean_confirm_dup(int x) {
  return x + 1;
}

int lean_confirm_dup(int x) {
  return x + 2;
}

int lean_confirm_unused(int x) {
  return x;
}
