/* Finder entry point for the self-contained macOS bundle. */
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static char *join_path(const char *base, const char *suffix) {
    size_t n = strlen(base) + strlen(suffix) + 1;
    char *p = malloc(n);
    if (p == NULL) { perror("FontCacheExport"); exit(1); }
    snprintf(p, n, "%s%s", base, suffix);
    return p;
}

int main(int argc, char **argv) {
    char small[1];
    uint32_t size = sizeof(small);
    _NSGetExecutablePath(small, &size);
    char *path = malloc(size);
    if (path == NULL || _NSGetExecutablePath(path, &size) != 0) return 1;
    char *full = realpath(path, NULL);
    free(path);
    if (full == NULL) { perror("FontCacheExport"); return 1; }
    char *slash = strrchr(full, '/');
    if (slash == NULL) return 1;
    *slash = '\0';
    char *python = join_path(full, "/../Resources/runtime/bin/python3.13");
    char *entry = join_path(full, "/../Resources/app/main.py");
    char *tcl = join_path(full, "/../Resources/runtime/lib/tcl9.0");
    char *tk = join_path(full, "/../Resources/runtime/lib/tk9.0");
    if (setenv("TCL_LIBRARY", tcl, 1) || setenv("TK_LIBRARY", tk, 1)) return 1;
    /* Isolated mode keeps user site-packages and the current directory out of
       the import path. -B leaves the sealed bundle read-only. */
    char **args = calloc((size_t)argc + 5, sizeof(*args));
    if (args == NULL) return 1;
    args[0] = python; args[1] = "-I"; args[2] = "-B"; args[3] = entry;
    for (int i = 1; i < argc; i++) args[i + 3] = argv[i];
    execv(python, args);
    perror("FontCacheExport runtime");
    return 1;
}
