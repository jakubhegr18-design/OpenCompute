# Third-Party Notices

OpenCompute is distributed under the MIT License (see [LICENSE](LICENSE)).

This file lists third-party software used by OpenCompute and projects that were
evaluated during its design. It does not change the license of any third-party
component. The full license text for each dependency is included in the
corresponding package distribution and at the upstream project.

This file is provided for attribution and information only. It is **not legal
advice**, and it does not guarantee that using this project is free of legal
risk.

## Runtime dependencies

These packages are installed from PyPI. They are not copied into this
repository.

| Package | Version | License | Copyright / maintainer |
|---|---:|---|---|
| [FastAPI](https://github.com/fastapi/fastapi) | 0.165.1 | MIT | Sebastián Ramírez and contributors |
| [Uvicorn](https://github.com/encode/uvicorn) | 0.55.0 | BSD-3-Clause | Tom Christie and contributors |
| [Pydantic](https://github.com/pydantic/pydantic) | 2.14.4 | MIT | Samuel Colvin and contributors |
| [pydantic-settings](https://github.com/pydantic/pydantic-settings) | 2.16.4 | MIT | Samuel Colvin and contributors |
| [psutil](https://github.com/giampaolo/psutil) | 7.2.2 | BSD-3-Clause | Giampaolo Rodola and contributors |
| [httpx](https://github.com/encode/httpx) | 0.29.0 | BSD-3-Clause | Tom Christie and contributors |
| [opentelemetry-api](https://github.com/open-telemetry/opentelemetry-python) | 1.45.3 | Apache-2.0 | OpenTelemetry Authors |

## Transitive dependencies

These packages are pulled in automatically by the runtime dependencies.

| Package | Version | License |
|---|---:|---|
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| certifi | 2026.11.20 | MPL-2.0 |
| click | 8.5.1 | BSD-3-Clause |
| colorama | 0.4.6 | BSD-3-Clause |
| h11 | 0.16.0 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| httptools | 0.9.0 | MIT |
| idna | 3.21 | BSD-3-Clause |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pydantic_core | 2.50.5 | MIT |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| PyYAML | 6.0.4 | MIT |
| starlette | 1.10.0 | BSD-3-Clause |
| typing-inspection | 0.4.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| watchfiles | 1.3.0 | MIT |
| websockets | 17.4 | BSD-3-Clause |

## Development dependencies

These packages are used only for testing and development.

| Package | Version | License |
|---|---:|---|
| pytest | 9.2.0 | MIT |
| pytest-asyncio | 1.5.0 | Apache-2.0 |
| iniconfig | 2.3.1 | MIT |
| pluggy | 1.7.0 | MIT |
| Pygments | 2.21.0 | BSD-2-Clause |

`pip` (MIT) is used to install dependencies but is not required by the project
at runtime.

## Evaluated projects

The following projects were studied while designing OpenCompute. They are
**not vendored, bundled, or required** by this repository, and no source code
from them has been copied into it. Their names and links are provided as
references and credit.

| Project | License | What it was used for |
|---|---|---|
| [NVIDIA PAIR](https://github.com/NVIDIA/Personal-AI-Router) | Apache-2.0 | Research into local AI routing and hardware-aware placement |
| [Ollama](https://github.com/ollama/ollama) | MIT | Future inference engine option |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | MIT | Future inference engine option |
| [LocalAI](https://github.com/mudler/LocalAI) | MIT | Future inference engine option |
| [exo](https://github.com/exo-explore/exo) | Apache-2.0 | Research into distributed inference |
| [Petals](https://github.com/bigscience-workshop/petals) | MIT | Research into distributed inference |
| [Ray](https://github.com/ray-project/ray) | Apache-2.0 | Evaluated and not adopted for scheduling |
| [Flower](https://github.com/adap/flower) | Apache-2.0 | Evaluated and not adopted for scheduling |

If any code from these projects is reused in the future, its license text and
attribution requirements must be added here before release.

## Models and data

OpenCompute does not include AI model weights or datasets. Model licenses are
separate from this project's software license. Anyone loading a model is
responsible for complying with that model's license and acceptable-use terms.

## Trademarks

NVIDIA, GeForce, CUDA, and related marks are trademarks or registered
trademarks of NVIDIA Corporation. Microsoft, Windows, and PowerShell are
trademarks of Microsoft Corporation. Python is a trademark of the Python
Software Foundation. GitHub is a trademark of GitHub, Inc. Other product and
company names are trademarks of their respective owners.

These marks are used only to describe hardware, software, or platforms that
this project interacts with. Their use does not imply endorsement, sponsorship,
or affiliation.

## Non-affiliation notice

OpenCompute is an independent, community project. It is **not affiliated with,
endorsed by, sponsored by, or connected to** the Open Compute Project
Foundation, NVIDIA Corporation, Microsoft Corporation, the Python Software
Foundation, GitHub, Inc., or any other organization named in this repository.

"Open Compute Project" and "OCP" are trademarks of the Open Compute Project
Foundation. This project does not claim those marks and does not present itself
as an official Open Compute Project effort.

## No warranty

To the maximum extent permitted by applicable law, this project and all
third-party components are provided **"as is"**, without warranty of any kind,
express or implied, including but not limited to the warranties of
merchantability, fitness for a particular purpose, title, and
non-infringement.

## Limitation of liability

To the maximum extent permitted by applicable law, the authors and contributors
are not liable for any claim, damages, or other liability, whether in an action
of contract, tort, or otherwise, arising from, out of, or in connection with
the software or its use.

## Changes to these notices

Dependencies and referenced projects may change as development continues. This
file should be updated whenever a dependency is added, removed, upgraded, or
vendored.
