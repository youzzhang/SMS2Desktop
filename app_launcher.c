#include <errno.h>
#include <limits.h>
#include <libgen.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int executable_file(const char *path) {
    return access(path, X_OK) == 0;
}

static int readable_file(const char *path) {
    return access(path, R_OK) == 0;
}

static int canonical_parent(const char *path, char *output, size_t output_size) {
    char buffer[PATH_MAX];
    if (realpath(path, buffer) == NULL) {
        return 0;
    }
    char *parent = dirname(buffer);
    if (parent == NULL || snprintf(output, output_size, "%s", parent) >= (int)output_size) {
        return 0;
    }
    return 1;
}

static int child_path(
    const char *base,
    const char *name,
    char *output,
    size_t output_size
) {
    int written = snprintf(output, output_size, "%s/%s", base, name);
    return written >= 0 && (size_t)written < output_size;
}

static int executable_path(char *output, size_t output_size) {
    uint32_t required_size = (uint32_t)output_size;
    if (_NSGetExecutablePath(output, &required_size) == 0) {
        return 1;
    }

    char *dynamic_path = calloc(required_size + 1, sizeof(char));
    if (dynamic_path == NULL) {
        return 0;
    }
    uint32_t dynamic_size = required_size;
    int result = _NSGetExecutablePath(dynamic_path, &dynamic_size) == 0;
    if (result && snprintf(output, output_size, "%s", dynamic_path) >= (int)output_size) {
        result = 0;
    }
    free(dynamic_path);
    return result;
}

int main(int argc, char **argv) {
    char executable_dir[PATH_MAX];
    char contents_dir[PATH_MAX];
    char app_dir[PATH_MAX];
    char project_dir[PATH_MAX];

    char resolved_executable_path[PATH_MAX];
    if (!executable_path(resolved_executable_path, sizeof(resolved_executable_path)) ||
        !canonical_parent(resolved_executable_path, executable_dir, sizeof(executable_dir))) {
        fprintf(stderr, "SMS2Desktop: cannot resolve app executable path\n");
        return 1;
    }
    if (!canonical_parent(executable_dir, contents_dir, sizeof(contents_dir))) {
        fprintf(stderr, "SMS2Desktop: cannot resolve app Contents path\n");
        return 1;
    }
    if (!canonical_parent(contents_dir, app_dir, sizeof(app_dir))) {
        fprintf(stderr, "SMS2Desktop: cannot resolve app bundle path\n");
        return 1;
    }
    if (!canonical_parent(app_dir, project_dir, sizeof(project_dir))) {
        fprintf(stderr, "SMS2Desktop: cannot resolve project path\n");
        return 1;
    }

    const char *python_env = getenv("SMS2DESKTOP_PYTHON");
    const char *python_candidates[] = {
        python_env,
        "/opt/homebrew/bin/python3",
        "/usr/local/bin/python3",
        "/usr/bin/python3",
        NULL,
    };
    const char *python = NULL;
    for (size_t index = 0; index < sizeof(python_candidates) / sizeof(python_candidates[0]) - 1; index++) {
        if (python_candidates[index] != NULL && executable_file(python_candidates[index])) {
            python = python_candidates[index];
            break;
        }
    }
    if (python == NULL) {
        fprintf(stderr, "SMS2Desktop: Python 3 not found\n");
        return 1;
    }

    char script_path[PATH_MAX];
    char config_path[PATH_MAX];
    if (!child_path(project_dir, "sms2desktop.py", script_path, sizeof(script_path))) {
        fprintf(stderr, "SMS2Desktop: script path is too long\n");
        return 1;
    }
    if (!readable_file(script_path)) {
        char resources_dir[PATH_MAX];
        if (!child_path(contents_dir, "Resources", resources_dir, sizeof(resources_dir)) ||
            !child_path(resources_dir, "sms2desktop.py", script_path, sizeof(script_path))) {
            fprintf(stderr, "SMS2Desktop: sms2desktop.py not found\n");
            return 2;
        }
        if (!readable_file(script_path)) {
            fprintf(stderr, "SMS2Desktop: bundled sms2desktop.py not found\n");
            return 2;
        }
    }

    if (!child_path(project_dir, "config.json", config_path, sizeof(config_path))) {
        fprintf(stderr, "SMS2Desktop: config path is too long\n");
        return 1;
    }
    if (!readable_file(config_path)) {
        char resources_dir[PATH_MAX];
        if (!child_path(contents_dir, "Resources", resources_dir, sizeof(resources_dir)) ||
            !child_path(resources_dir, "config.json", config_path, sizeof(config_path))) {
            fprintf(stderr, "SMS2Desktop: config.json not found\n");
            return 2;
        }
        if (!readable_file(config_path)) {
            fprintf(stderr, "SMS2Desktop: bundled config.json not found\n");
            return 2;
        }
    }

    setenv("PYTHONUNBUFFERED", "1", 1);
    size_t child_argc = (size_t)argc + 3;
    char **child_argv = calloc(child_argc + 1, sizeof(char *));
    if (child_argv == NULL) {
        fprintf(stderr, "SMS2Desktop: unable to allocate launcher arguments\n");
        return 1;
    }

    size_t position = 0;
    child_argv[position++] = (char *)python;
    child_argv[position++] = script_path;
    child_argv[position++] = "--config";
    child_argv[position++] = config_path;
    for (int index = 1; index < argc; index++) {
        child_argv[position++] = argv[index];
    }
    child_argv[position] = NULL;

    execv(python, child_argv);
    fprintf(stderr, "SMS2Desktop: cannot start Python: %s\n", strerror(errno));
    free(child_argv);
    return 1;
}
