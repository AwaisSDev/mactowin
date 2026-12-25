/*
 * maclayer launcher - a tiny Windows stub that starts the real program of a
 * converted app (javaw.exe + jar, pythonw.exe + script, ...).
 *
 * The launch configuration lives in an RCDATA resource named "MACLAYER"
 * (written by maclayer's pure-Python PE editor) or, as a fallback, in a file
 * "<exe name>.launch" next to the executable. Format: UTF-8, one key=value per
 * line:
 *
 *   exe=runtime\bin\javaw.exe        program to run (relative to the exe dir)
 *   arg=-jar                         one argument per line (repeatable)
 *   arg={app}\app\main.jar           {app} expands to the exe directory
 *   cwd={app}\app                    working directory (optional; default: the exe directory,
 *                                    "*" keeps the caller's, as command-line tools need)
 *   env=NAME=value                   extra environment variables (repeatable)
 *   wait=1                           wait for the child and return its exit code
 *
 * Any arguments given to the launcher are appended to the child's command line.
 *
 * SPDX-License-Identifier: MIT
 */
#define WIN32_LEAN_AND_MEAN
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <shellapi.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#define MAXCMD 32768

static wchar_t app_dir[MAX_PATH * 2];

static void fail(const wchar_t *msg, const wchar_t *detail) {
    wchar_t buf[2048];
    _snwprintf(buf, 2047, L"%ls\n\n%ls", msg, detail ? detail : L"");
    buf[2047] = 0;
    HANDLE err = GetStdHandle(STD_ERROR_HANDLE);
    DWORD mode;
    if (err && err != INVALID_HANDLE_VALUE && GetConsoleMode(err, &mode)) {
        DWORD w;
        WriteConsoleW(err, buf, (DWORD)wcslen(buf), &w, NULL);
        WriteConsoleW(err, L"\n", 1, &w, NULL);
    } else {
        MessageBoxW(NULL, buf, L"maclayer launcher", MB_ICONERROR | MB_OK);
    }
    ExitProcess(1);
}

/* Replace every "{app}" with the launcher directory. */
static void expand(const wchar_t *in, wchar_t *out, size_t outlen) {
    size_t o = 0;
    size_t alen = wcslen(app_dir);
    while (*in && o + 1 < outlen) {
        if (wcsncmp(in, L"{app}", 5) == 0) {
            if (o + alen + 1 >= outlen) break;
            wcscpy(out + o, app_dir);
            o += alen;
            in += 5;
        } else {
            out[o++] = *in++;
        }
    }
    out[o] = 0;
}

/* Quote one argument following the MSVCRT/CommandLineToArgvW rules. */
static void append_arg(wchar_t *cmd, size_t cap, const wchar_t *arg) {
    size_t len = wcslen(cmd);
    if (len && len + 1 < cap) cmd[len++] = L' ';
    int needs = (*arg == 0) || wcspbrk(arg, L" \t\n\v\"") != NULL;
    if (!needs) {
        if (len + wcslen(arg) + 1 < cap) wcscpy(cmd + len, arg);
        return;
    }
    if (len + 1 < cap) cmd[len++] = L'"';
    for (const wchar_t *p = arg;; p++) {
        unsigned slashes = 0;
        while (*p == L'\\') { p++; slashes++; }
        if (*p == 0) {
            for (unsigned i = 0; i < slashes * 2 && len + 1 < cap; i++) cmd[len++] = L'\\';
            break;
        } else if (*p == L'"') {
            for (unsigned i = 0; i < slashes * 2 + 1 && len + 1 < cap; i++) cmd[len++] = L'\\';
            if (len + 1 < cap) cmd[len++] = L'"';
        } else {
            for (unsigned i = 0; i < slashes && len + 1 < cap; i++) cmd[len++] = L'\\';
            if (len + 1 < cap) cmd[len++] = *p;
        }
    }
    if (len + 1 < cap) cmd[len++] = L'"';
    cmd[len] = 0;
}

static char *load_config(DWORD *size) {
    HRSRC r = FindResourceW(NULL, L"MACLAYER", MAKEINTRESOURCEW(10) /* RT_RCDATA */);
    if (r) {
        HGLOBAL g = LoadResource(NULL, r);
        DWORD n = SizeofResource(NULL, r);
        if (g && n) {
            char *buf = (char *)malloc(n + 1);
            memcpy(buf, LockResource(g), n);
            buf[n] = 0;
            *size = n;
            return buf;
        }
    }
    /* fallback: <exe>.launch */
    wchar_t path[MAX_PATH * 2];
    GetModuleFileNameW(NULL, path, MAX_PATH * 2);
    wchar_t *dot = wcsrchr(path, L'.');
    if (dot) wcscpy(dot, L".launch");
    HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (h == INVALID_HANDLE_VALUE) return NULL;
    DWORD n = GetFileSize(h, NULL), got = 0;
    char *buf = (char *)malloc(n + 1);
    ReadFile(h, buf, n, &got, NULL);
    CloseHandle(h);
    buf[got] = 0;
    *size = got;
    return buf;
}

int WINAPI wWinMain(HINSTANCE hi, HINSTANCE hp, LPWSTR cl, int show) {
    (void)hi; (void)hp; (void)cl; (void)show;
    GetModuleFileNameW(NULL, app_dir, MAX_PATH * 2);
    wchar_t *slash = wcsrchr(app_dir, L'\\');
    if (slash) *slash = 0;

    DWORD csize = 0;
    char *cfg = load_config(&csize);
    if (!cfg) fail(L"This launcher has no launch configuration.", L"Re-run maclayer to rebuild the app.");

    int wlen = MultiByteToWideChar(CP_UTF8, 0, cfg, (int)csize, NULL, 0);
    wchar_t *wcfg = (wchar_t *)calloc(wlen + 1, sizeof(wchar_t));
    MultiByteToWideChar(CP_UTF8, 0, cfg, (int)csize, wcfg, wlen);

    static wchar_t exe[MAXCMD], cmd[MAXCMD], cwd[MAXCMD], tmp[MAXCMD];
    exe[0] = cmd[0] = cwd[0] = 0;
    int wait = 0;

    wchar_t *next = wcfg;
    while (next && *next) {
        wchar_t *line = next;
        wchar_t *nl = wcspbrk(line, L"\r\n");
        if (nl) {
            *nl = 0;
            next = nl + 1;
        } else {
            next = NULL;
        }
        if (line[0] == 0xFEFF) line++;
        if (line[0] == L'#' || line[0] == 0) continue;
        wchar_t *eq = wcschr(line, L'=');
        if (!eq) continue;
        *eq = 0;
        wchar_t *key = line, *val = eq + 1;
        if (wcscmp(key, L"exe") == 0) {
            expand(val, tmp, MAXCMD);
            if (!wcschr(tmp, L':') && tmp[0] != L'\\') {
                _snwprintf(exe, MAXCMD - 1, L"%ls\\%ls", app_dir, tmp);
            } else {
                wcscpy(exe, tmp);
            }
        } else if (wcscmp(key, L"arg") == 0) {
            expand(val, tmp, MAXCMD);
            append_arg(cmd, MAXCMD, tmp);
        } else if (wcscmp(key, L"cwd") == 0) {
            expand(val, cwd, MAXCMD);
        } else if (wcscmp(key, L"env") == 0) {
            wchar_t *eq2 = wcschr(val, L'=');
            if (eq2) {
                *eq2 = 0;
                expand(eq2 + 1, tmp, MAXCMD);
                SetEnvironmentVariableW(val, tmp);
            }
        } else if (wcscmp(key, L"wait") == 0) {
            wait = (val[0] == L'1');
        }
    }
    if (!exe[0]) fail(L"Launch configuration has no 'exe=' entry.", NULL);
    if (GetFileAttributesW(exe) == INVALID_FILE_ATTRIBUTES) fail(L"Program not found:", exe);

    /* Full command line: "exe" configured-args user-args */
    static wchar_t full[MAXCMD];
    full[0] = 0;
    append_arg(full, MAXCMD, exe);
    if (cmd[0]) {
        wcsncat(full, L" ", MAXCMD - wcslen(full) - 1);
        wcsncat(full, cmd, MAXCMD - wcslen(full) - 1);
    }
    int argc = 0;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    for (int i = 1; argv && i < argc; i++) append_arg(full, MAXCMD, argv[i]);

    SetEnvironmentVariableW(L"MACLAYER_APP_DIR", app_dir);

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    const wchar_t *work = wcscmp(cwd, L"*") == 0 ? NULL : cwd[0] ? cwd : app_dir;
    if (!CreateProcessW(exe, full, NULL, NULL, TRUE, 0, NULL, work, &si, &pi)) {
        wchar_t err[512];
        _snwprintf(err, 511, L"%ls (error %lu)", exe, GetLastError());
        fail(L"Could not start the application:", err);
    }
    DWORD code = 0;
    if (wait) {
        WaitForSingleObject(pi.hProcess, INFINITE);
        GetExitCodeProcess(pi.hProcess, &code);
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return (int)code;
}

/* Console-subsystem builds enter through main(). */
int main(void) { return wWinMain(GetModuleHandleW(NULL), NULL, GetCommandLineW(), SW_SHOWDEFAULT); }
