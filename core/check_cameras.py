"""Diagnóstico local do instalador. Não abre a transmissão."""
import cv2
from cv2_enumerate_cameras import enumerate_cameras


def main():
    found = False
    for backend, label in ((cv2.CAP_DSHOW, "DirectShow"), (cv2.CAP_MSMF, "MSMF")):
        try:
            for camera in enumerate_cameras(backend):
                print(f"{label} [{camera.index}] {camera.name}")
                found = True
        except (RuntimeError, OSError, cv2.error) as exc:
            print(f"Aviso ao consultar {label}: {exc}")
    if not found:
        print("Nenhuma câmera detectada. Confira a conexão e as permissões do Windows.")
    print("Dependências de câmera carregadas. A captura não foi testada.")


if __name__ == "__main__":
    main()
