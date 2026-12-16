#!/usr/bin/env python3
"""Export only the named synthetic UI checkpoints from successful simulator runs."""
import argparse
import base64
import html
import json
from pathlib import Path
import re
import subprocess
import tempfile

STEPS = [
    ("01-entry", "Entrada", "Escribe o dicta el gasto", "Introduce el valor y el concepto. Puedes añadir la cuenta que usaste."),
    ("02-preview", "Revisión", "Revisa antes de guardar", "Comprueba el valor, el concepto, la cuenta y la fecha. En este punto todavía puedes cancelar."),
    ("03-details", "Detalles", "Consulta la clasificación", "Desplázate y abre Detalles si quieres ver la categoría y el presupuesto. Este paso es opcional."),
    ("04-receipt", "Resultado", "Confirma con Registrar", "La prueba simula una respuesta satisfactoria. El campo queda libre para el próximo gasto."),
    ("05-clarification", "Otro caso", "Si falta el propósito", "En este ejemplo distinto, corrige el texto en el mismo campo y vuelve a revisarlo. Nuevo gasto inicia otra captura."),
]
TESTS = {
    "Watch": ("watchOS Simulator", "PersonalWatchAppWatchUITests", "testExpensePreviewNeedsExplicitConfirmationAndCommitsOnce", "testExpenseClarificationPreservesTextWithoutConfirmation"),
    "iPhone": ("iOS Simulator", "PersonalWatchAppUITests", "testExpenseRequiresExplicitConfirmationBeforeCommit", "testExpenseClarificationPreservesText"),
}


def extract(device, bundle):
    platform, suite, regular, alternate = TESTS[device]
    cmd = ["xcrun", "xcresulttool"]
    summary = json.loads(subprocess.check_output(cmd + ["get", "test-results", "summary", "--path", str(bundle)]))
    platforms = {entry["device"]["platform"] for entry in summary["devicesAndConfigurations"]}
    if summary["result"] != "Passed" or platforms != {platform}:
        raise ValueError(f"Expected a passing {platform} result")
    shots = {}
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp) / "attachments"
        subprocess.run(cmd + ["export", "attachments", "--path", str(bundle), "--output-path",
                              str(folder), "--filter", f"Review-{device}-*"], check=True, stdout=subprocess.DEVNULL)
        for case in json.loads((folder / "manifest.json").read_text()):
            for item in case["attachments"]:
                for key, *_ in STEPS:
                    test = alternate if key == "05-clarification" else regular
                    if case["testIdentifier"] != f"{suite}/{test}()":
                        continue
                    if not item["suggestedHumanReadableName"].startswith(f"Review-{device}-{key}_"):
                        continue
                    path = (folder / item["exportedFileName"]).resolve()
                    if path.parent != folder.resolve() or item["isAssociatedWithFailure"] or key in shots:
                        raise ValueError(f"Invalid or repeated checkpoint {key}")
                    data = path.read_bytes()
                    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                        raise ValueError("Expected PNG attachment")
                    shots[key] = data
    if set(shots) != {s[0] for s in STEPS}:
        raise ValueError(f"Incomplete {device} review. Found {sorted(shots)}")
    return shots


def gallery(images, version):
    template = (Path(__file__).parent / "expense_review.html").read_text()
    cards = []
    for n, (key, label, title, note) in enumerate(STEPS, 1):
        pictures = []
        for device in TESTS:
            encoded = base64.b64encode(images[device][key]).decode("ascii")
            pictures.append(f'<img class="{device}" alt="{device} · {title}" src="data:image/png;base64,{encoded}">')
        cards.append(f'<article id="s{n}"><div class="shots">{"".join(pictures)}</div>'
                     f'<div class="copy"><b>0{n} &nbsp; / &nbsp; {label}</b><h2>{title}</h2><p>{note}</p></div></article>')
    return template.replace("{{version}}", html.escape(version)).replace("{{cards}}", "\n".join(cards))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", required=True, type=Path)
    parser.add_argument("--iphone", required=True, type=Path)
    parser.add_argument("--version", required=True, help="Version and build of both tested apps")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+ \(\d+\)", args.version):
        parser.error("Use version format 0.0.0 (0)")
    images = {device: extract(device, getattr(args, device.lower())) for device in TESTS}
    page = gallery(images, args.version)
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    for device, shots in images.items():
        for key, data in shots.items():
            (args.output / f"{device}-{key}.png").write_bytes(data)
    (args.output / "Gasto.html").write_text(page)
    print(args.output / "Gasto.html")


if __name__ == "__main__":
    main()
