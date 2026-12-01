"""Minimal C API client for the separately built, patched DuckDB library.

Keeping it separate from the installed Python wheel avoids mixing C++ ABIs.
Only scalar rows are needed here; result ownership always stays in this client.
"""
import ctypes as C
from pathlib import Path


class Result(C.Structure):
    _fields_ = [('deprecated_column_count', C.c_uint64),
                ('deprecated_row_count', C.c_uint64),
                ('deprecated_rows_changed', C.c_uint64),
                ('deprecated_columns', C.c_void_p),
                ('deprecated_error_message', C.c_void_p),
                ('internal_data', C.c_void_p)]


class Connection:
    def __init__(self, library):
        self.library_path = Path(library).resolve()
        self.lib = C.CDLL(str(self.library_path), mode=C.RTLD_LOCAL)
        signatures = {
            'duckdb_open': ([C.c_char_p, C.POINTER(C.c_void_p)], C.c_int),
            'duckdb_connect': ([C.c_void_p, C.POINTER(C.c_void_p)], C.c_int),
            'duckdb_disconnect': ([C.POINTER(C.c_void_p)], None),
            'duckdb_close': ([C.POINTER(C.c_void_p)], None),
            'duckdb_query': ([C.c_void_p, C.c_char_p, C.POINTER(Result)], C.c_int),
            'duckdb_result_error': ([C.POINTER(Result)], C.c_char_p),
            'duckdb_destroy_result': ([C.POINTER(Result)], None),
            'duckdb_row_count': ([C.POINTER(Result)], C.c_uint64),
            'duckdb_column_count': ([C.POINTER(Result)], C.c_uint64),
            'duckdb_value_varchar': ([C.POINTER(Result), C.c_uint64, C.c_uint64], C.c_void_p),
            'duckdb_free': ([C.c_void_p], None),
            'duckdb_prepare': ([C.c_void_p, C.c_char_p, C.POINTER(C.c_void_p)], C.c_int),
            'duckdb_prepare_error': ([C.c_void_p], C.c_char_p),
            'duckdb_destroy_prepare': ([C.POINTER(C.c_void_p)], None),
            'duckdb_execute_prepared': ([C.c_void_p, C.POINTER(Result)], C.c_int),
            'duckdb_interrupt': ([C.c_void_p], None),
            'duckdb_cardest_clear': ([], None),
            'duckdb_cardest_add': ([C.c_char_p, C.c_double], C.c_int),
            'duckdb_cardest_trace': ([], C.c_char_p),
            'duckdb_library_version': ([], C.c_char_p),
        }
        for name, (args, result) in signatures.items():
            f = getattr(self.lib, name)
            f.argtypes, f.restype = args, result
        self.database, self.handle = C.c_void_p(), C.c_void_p()
        if self.lib.duckdb_open(None, C.byref(self.database)):
            raise RuntimeError('Cannot open patched DuckDB')
        if self.lib.duckdb_connect(self.database, C.byref(self.handle)):
            raise RuntimeError('Cannot connect to patched DuckDB')

    def _rows(self, result, status):
        try:
            if status:
                error = self.lib.duckdb_result_error(C.byref(result))
                raise RuntimeError(error.decode() if error else 'DuckDB query failed')
            rows = []
            for r in range(self.lib.duckdb_row_count(C.byref(result))):
                row = []
                for c in range(self.lib.duckdb_column_count(C.byref(result))):
                    ptr = self.lib.duckdb_value_varchar(C.byref(result), c, r)
                    try:
                        row.append(C.string_at(ptr).decode() if ptr else None)
                    finally:
                        if ptr:
                            self.lib.duckdb_free(ptr)
                rows.append(tuple(row))
            return rows
        finally:
            self.lib.duckdb_destroy_result(C.byref(result))

    def query(self, statement):
        result = Result()
        status = self.lib.duckdb_query(self.handle, statement.encode(), C.byref(result))
        return self._rows(result, status)

    def prepare(self, statement):
        prepared = C.c_void_p()
        if self.lib.duckdb_prepare(self.handle, statement.encode(), C.byref(prepared)):
            error = self.lib.duckdb_prepare_error(prepared)
            message = error.decode() if error else 'DuckDB prepare failed'
            self.lib.duckdb_destroy_prepare(C.byref(prepared))
            raise RuntimeError(message)
        return prepared

    def execute_prepared(self, prepared):
        result = Result()
        status = self.lib.duckdb_execute_prepared(prepared, C.byref(result))
        return self._rows(result, status)

    def destroy_prepared(self, prepared):
        self.lib.duckdb_destroy_prepare(C.byref(prepared))

    def install(self, estimates):
        self.lib.duckdb_cardest_clear()
        for tables, value in estimates.items():
            if self.lib.duckdb_cardest_add(','.join(sorted(tables)).encode(), float(value)):
                raise ValueError((tables, value))

    def trace(self):
        text = self.lib.duckdb_cardest_trace().decode()
        return [dict(tables=key.split(','), estimate=float(value))
                for key, value in (line.split('\t') for line in text.splitlines())]

    def interrupt(self):
        self.lib.duckdb_interrupt(self.handle)

    def close(self):
        self.lib.duckdb_cardest_clear()
        self.lib.duckdb_disconnect(C.byref(self.handle))
        self.lib.duckdb_close(C.byref(self.database))
