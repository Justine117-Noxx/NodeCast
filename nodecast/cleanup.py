import os
import time
import threading

FILE_TTL_SECONDS = 30 * 60  # 30 minutes (1,800 seconds)


def cleanup_loop(upload_dir: str, interval: int = 10) -> None:
    """Continuously scans upload_dir and permanently deletes files older than 30 minutes."""
    while True:
        now = time.time()
        try:
            for filename in os.listdir(upload_dir):
                filepath = os.path.join(upload_dir, filename)
                if os.path.isfile(filepath):
                    file_age = now - os.path.getmtime(filepath)
                    if file_age >= FILE_TTL_SECONDS:
                        try:
                            os.remove(filepath)
                            print(f"[Cleanup] Deleted expired file: {filename}")
                        except OSError as err:
                            print(f"[Cleanup] Could not delete {filename}: {err}")
        except OSError:
            pass
        time.sleep(interval)


def start_cleanup_daemon(upload_dir: str) -> threading.Thread:
    """Starts the background cleanup worker as a daemon thread."""
    os.makedirs(upload_dir, exist_ok=True)
    thread = threading.Thread(target=cleanup_loop, args=(upload_dir,), daemon=True)
    thread.start()
    return thread


def wipe_all_files(upload_dir: str) -> None:
    """Removes all remaining files in upload_dir when the host terminates the session."""
    if not os.path.exists(upload_dir):
        return
    for filename in os.listdir(upload_dir):
        filepath = os.path.join(upload_dir, filename)
        if os.path.isfile(filepath):
            try:
                os.remove(filepath)
            except OSError:
                pass