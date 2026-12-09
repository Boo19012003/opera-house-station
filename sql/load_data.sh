#!/bin/sh

metro_load_data() {
    case "${1:-reference}" in
        reference) filename=02_seed_reference.sql ;;
        demo) filename=03_seed_demo.sql ;;
        screenshot) filename=05_register_b1_screenshot.sql ;;
        station) filename=07_import_b1_spaces.sql ;;
        *) printf 'Unknown data import: %s\n' "$1" >&2; return 1 ;;
    esac

    source_file=$(realpath -e "/metro-data/sql/$filename") || return 1
    case "$source_file" in
        /metro-data/sql/*) ;;
        *) printf 'Data file must resolve inside /metro-data/sql: %s\n' "$filename" >&2; return 1 ;;
    esac
    if [ ! -f "$source_file" ]; then
        printf 'Data file must be a regular file: %s\n' "$filename" >&2
        return 1
    fi

    psql --no-psqlrc --set ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --file "$source_file"
}

metro_load_data "$@"
