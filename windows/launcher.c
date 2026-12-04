#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

int wmain(int argc, wchar_t **argv) {
    wchar_t directory[32768];
    wchar_t python[32768];
    wchar_t command[32768];
    DWORD length = GetModuleFileNameW(NULL, directory, 32768);
    if (length == 0 || length >= 32768) {
        puts("Nao foi possivel localizar a pasta do RaspCam.");
        return 1;
    }
    wchar_t *separator = wcsrchr(directory, L'\\');
    if (separator == NULL) return 1;
    *separator = L'\0';

    const wchar_t *mode = L"";
    if (argc > 1 && wcscmp(argv[1], L"--check") == 0) mode = L"--check";
    if (argc > 1 && wcscmp(argv[1], L"--smoke") == 0) mode = L"--smoke";
    if (swprintf(python, 32768, L"%ls\\runtime\\python.exe", directory) < 0 ||
        swprintf(command, 32768, L"\"%ls\" -u \"%ls\\desktop.py\" %ls",
                 python, directory, mode) < 0) return 1;

    STARTUPINFOW startup = {.cb = sizeof(startup)};
    PROCESS_INFORMATION process;
    DWORD status = 1;
    if (CreateProcessW(python, command, NULL, NULL, FALSE, 0, NULL, directory,
                       &startup, &process)) {
        CloseHandle(process.hThread);
        WaitForSingleObject(process.hProcess, INFINITE);
        GetExitCodeProcess(process.hProcess, &status);
        CloseHandle(process.hProcess);
    } else {
        printf("Nao foi possivel iniciar o Python do pacote (erro %lu).\n", GetLastError());
    }
    if (status != 0 && argc == 1) {
        puts("\nRaspCam encerrou com erro. Extraia todo o ZIP antes de abrir.");
        puts("Pressione Enter para fechar.");
        getchar();
    }
    return (int)status;
}
