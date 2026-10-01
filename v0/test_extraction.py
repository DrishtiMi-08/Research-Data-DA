"""Run extract_datasets() over real abstracts and print output to eyeball.

Not a pytest suite -- this is the "paste 5-10 real abstracts and eyeball
quality" step from PROJECT_PLAN.md v0 Step 2. Run directly:

    python v0/test_extraction.py
"""

import json

from extract_datasets import extract_datasets

# Fill in with real abstracts (yours + a few pulled from real papers).
ABSTRACTS = [
    (
        "EV predictive maintenance: FBG sensors + QVC",
        """In order to ensure the dependability and durability of Electric
        Vehicles (EVs), there is an increasing requirement for improved
        maintenance systems. This research combines optical and quantum
        approaches to present a unique methodology for the predictive
        maintenance of EV components. High-resolution, real-time data on
        vital components including the battery, electric motor, and power
        electronics are captured by the Fiber Bragg Grating (FBG) sensors.
        These sensors are useful because of their high sensitivity, ability
        to multiplex, and resilience to electromagnetic interference. A
        Quantum Variational Classifier (QVC) with quantum computing is
        proposed to manage massive datasets and improve prediction
        accuracy""",
    ),
    (
        "EV mobile charging: MCaaS + VQNN/LSTM",
        """The widespread adoption of Electric Vehicles (EV) is hindered by
        range anxiety and the limited flexibility of Fixed Charging Points
        (FCP). There is a pressing need for intelligent, adaptive solutions
        that ensure timely EV charging while minimising infrastructure costs
        and grid stress. To address this challenge, we propose to integrate
        Mobile Charging as a Service (MCaaS) with Machine Learning (ML). We
        develop a simulation environment modelling 50 EVs operating within
        an urban area, where GEECharge Mobile Charging Units (MCU) are
        dynamically dispatched to charge EVs with low-battery charge
        events. We use a Variational Quantum Neural Network (VQNN) and a
        LSTM""",
    ),
    (
        "Battery anomaly detection: Quantum K-Means",
        """Anomalies such as cell degradation, thermal runaway, and
        overcurrent conditions can lead to severe performance issues and
        potential hazards. Clustering-based anomaly detection is a common
        approach for identifying such irregularities, but traditional
        methods like K-Means face challenges in efficiently processing
        high-dimensional battery monitoring data, adapting to dynamic
        changes, and distinguishing between transient fluctuations and
        genuine anomalies. Quantum K-Means, which utilizes quantum state
        encoding and entanglement, offers a different approach by
        accelerating distance computations between data points and
        centroids, improving performance in real-time applications. This
        study focuses on detecting defective battery cells through anomaly
        detection while also ensuring cell balancing to enhance battery
        longevity. By integrating real-time clustering with historical
        trend analysis, the detection framework can effectively distinguish
        between persistent faults and tempora""",
    ),
    (
        "Sanity check: BERT (known abstract, explicitly names datasets)",
        """We introduce a new language representation model called BERT.
        Unlike recent language representation models, BERT is designed to
        pre-train deep bidirectional representations from unlabeled text by
        jointly conditioning on both left and right context in all layers.
        As a result, the pre-trained BERT model can be fine-tuned with just
        one additional output layer to create state-of-the-art models for a
        wide range of tasks. BERT is conceptually simple and empirically
        powerful. It obtains new state-of-the-art results on eleven natural
        language processing tasks, including pushing the GLUE score to
        80.5% (7.7% point absolute improvement), MultiNLI accuracy to 86.7%
        (4.6% absolute improvement), SQuAD v1.1 question answering Test F1
        to 93.2 (1.5 point absolute improvement) and SQuAD v2.0 Test F1 to
        83.1 (5.1 point absolute improvement).""",
    ),
]


def main():
    if not ABSTRACTS:
        print("ABSTRACTS is empty -- add real abstracts to test_extraction.py first.")
        return

    for label, abstract in ABSTRACTS:
        print(f"\n{'=' * 80}\n{label}\n{'=' * 80}")
        print(abstract.strip()[:300] + ("..." if len(abstract) > 300 else ""))
        print("-" * 80)
        try:
            result = extract_datasets(abstract)
        except Exception as e:
            print(f"ERROR: {e}")
            continue
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
