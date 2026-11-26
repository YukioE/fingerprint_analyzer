#!/usr/bin/env python3
"""Evaluate classifier behavior and feature importance with stratified cross-validation."""

import argparse
import sys
from pathlib import Path

from sklearn.neighbors import KNeighborsClassifier
from sklearn.tree import DecisionTreeClassifier, plot_tree

from fingerprint_analyzer.ml import (
    _new_classifier,
    _stratified_folds,
    first_dataset,
    load_feature_dataset,
)

PLOT_DPI = 300


def main() -> int:
    """Train evaluation models, create plots, and report cross-validation scores."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "dataset",
        nargs="?",
        type=Path,
        default=None,
        help="fingerprint feature CSV (defaults to the first CSV in the data directory)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="save plots beside this path (the pruning plot uses this exact filename)",
    )
    args = parser.parse_args()

    try:
        dataset_path = args.dataset or first_dataset()
        features, labels, feature_names = load_feature_dataset(dataset_path)
        folds = _stratified_folds(labels)
        fold_data = [
            (
                [features[index] for index in training_indices],
                [labels[index] for index in training_indices],
                [features[index] for index in testing_indices],
                [labels[index] for index in testing_indices],
            )
            for training_indices, testing_indices in folds
        ]

        ccp_alphas = sorted(
            {
                float(alpha)
                for training_features, training_labels, _, _ in fold_data
                for alpha in DecisionTreeClassifier(
                    max_features="sqrt",
                    random_state=22,
                )
                .cost_complexity_pruning_path(training_features, training_labels)
                .ccp_alphas
            }
        )
        pruning_classifiers = [
            [
                DecisionTreeClassifier(
                    max_features="sqrt",
                    random_state=22,
                    ccp_alpha=alpha,
                ).fit(
                    training_features, training_labels
                )
                for alpha in ccp_alphas
            ]
            for training_features, training_labels, _, _ in fold_data
        ]
        train_scores = []
        test_scores = []
        for alpha_index in range(len(ccp_alphas)):
            train_scores.append(
                sum(
                    classifiers[alpha_index].score(training_features, training_labels)
                    for (training_features, training_labels, _, _), classifiers in zip(
                        fold_data, pruning_classifiers
                    )
                )
                / len(fold_data)
            )
            test_scores.append(
                sum(
                    classifiers[alpha_index].score(testing_features, testing_labels)
                    for (_, _, testing_features, testing_labels), classifiers in zip(
                        fold_data, pruning_classifiers
                    )
                )
                / len(fold_data)
            )

        decision_trees = [
            _new_classifier("decision-tree", len(training_features)).fit(
                training_features, training_labels
            )
            for training_features, training_labels, _, _ in fold_data
        ]
        decision_tree = decision_trees[0]
        random_forests = [
            _new_classifier("random-forest", len(training_features)).fit(
                training_features, training_labels
            )
            for training_features, training_labels, _, _ in fold_data
        ]
        extra_trees_models = [
            _new_classifier("extra-trees", len(training_features)).fit(
                training_features, training_labels
            )
            for training_features, training_labels, _, _ in fold_data
        ]
        gradient_boosting_models = [
            _new_classifier("gradient-boosting", len(training_features)).fit(
                training_features, training_labels
            )
            for training_features, training_labels, _, _ in fold_data
        ]

        max_k = min(
            25, min(len(training_features) for training_features, *_ in fold_data)
        )
        knn_models = [
            [
                KNeighborsClassifier(n_neighbors=k, metric="cosine").fit(
                    training_features, training_labels
                )
                for k in range(1, max_k + 1)
            ]
            for training_features, training_labels, _, _ in fold_data
        ]
        knn_train_scores = []
        knn_test_scores = []
        for k_index in range(max_k):
            knn_train_scores.append(
                sum(
                    classifiers[k_index].score(training_features, training_labels)
                    for (training_features, training_labels, _, _), classifiers in zip(
                        fold_data, knn_models
                    )
                )
                / len(fold_data)
            )
            knn_test_scores.append(
                sum(
                    classifiers[k_index].score(testing_features, testing_labels)
                    for (_, _, testing_features, testing_labels), classifiers in zip(
                        fold_data, knn_models
                    )
                )
                / len(fold_data)
            )

        try:
            import matplotlib
            from matplotlib.backends import BackendFilter, backend_registry
            import matplotlib.pyplot as plt
        except ImportError as error:
            raise RuntimeError(
                "Plotting requires matplotlib; install with "
                "`python -m pip install -e '.[plotting]'`"
            ) from error

        best_index = max(range(len(test_scores)), key=test_scores.__getitem__)
        print(
            f"Best cross-validation accuracy: {test_scores[best_index]:.1%} "
            f"at ccp_alpha={ccp_alphas[best_index]:.6g}"
        )

        best_k_index = max(range(len(knn_test_scores)), key=knn_test_scores.__getitem__)
        print(
            f"Best KNN cross-validation accuracy: "
            f"{knn_test_scores[best_k_index]:.1%} "
            f"at k={best_k_index + 1} (cosine distance)"
        )

        figures = []
        figure, axis = plt.subplots()
        axis.set_xlabel("alpha")
        axis.set_ylabel("accuracy")
        axis.set_title("Mean fold accuracy vs alpha")
        axis.plot(
            ccp_alphas,
            train_scores,
            label="train",
            drawstyle="steps-post",
        )
        axis.plot(
            ccp_alphas,
            test_scores,
            label="validation",
            drawstyle="steps-post",
        )
        axis.legend()
        figure.tight_layout()
        figures.append(("decision_tree_pruning", figure))

        figure, axis = plt.subplots(figsize=(20, 12))
        plot_tree(
            decision_tree,
            feature_names=feature_names,
            class_names=decision_tree.classes_,
            filled=True,
            rounded=True,
            fontsize=8,
            ax=axis,
        )
        axis.set_title("Full decision tree structure")
        figure.tight_layout()
        figures.append(("decision_tree_structure", figure))

        tree_importances = sum(
            model.feature_importances_ for model in decision_trees
        ) / len(fold_data)
        forest_importances = sum(
            model.feature_importances_ for model in random_forests
        ) / len(random_forests)
        extra_trees_importances = sum(
            model.feature_importances_ for model in extra_trees_models
        ) / len(extra_trees_models)
        gradient_boosting_importances = sum(
            model.feature_importances_ for model in gradient_boosting_models
        ) / len(gradient_boosting_models)
        averaged_importances = (
            tree_importances
            + forest_importances
            + extra_trees_importances
            + gradient_boosting_importances
        ) / 4
        importance_plots = (
            ("feature_importance_decision_tree", "Decision tree", tree_importances),
            ("feature_importance_random_forest", "Random forest", forest_importances),
            ("feature_importance_extra_trees", "Extra Trees", extra_trees_importances),
            (
                "feature_importance_gradient_boosting",
                "Gradient boosting",
                gradient_boosting_importances,
            ),
            (
                "feature_importance_average",
                "Mean across tree-based models",
                averaged_importances,
            ),
        )
        for filename, title, values in importance_plots:
            top_indices = sorted(
                range(len(feature_names)),
                key=values.__getitem__,
                reverse=True,
            )[:15]
            top_indices.reverse()
            figure, axis = plt.subplots(figsize=(10, 7))
            axis.barh(
                range(len(top_indices)),
                [values[index] for index in top_indices],
            )
            axis.set_yticks(range(len(top_indices)))
            axis.set_yticklabels([feature_names[index] for index in top_indices])
            axis.set_xlabel("feature importance")
            axis.set_title(f"Feature importance: {title}")
            figure.tight_layout()
            figures.append((filename, figure))

        figure, axis = plt.subplots()
        k_values = range(1, max_k + 1)
        axis.plot(k_values, knn_train_scores, label="train")
        axis.plot(k_values, knn_test_scores, label="cross-validation")
        axis.set_xticks(list(k_values))
        axis.set_xlabel("number of neighbors (k)")
        axis.set_ylabel("accuracy")
        axis.set_title("KNN accuracy by k (cosine distance)")
        axis.legend()
        figure.tight_layout()
        figures.append(("knn_effect_of_k", figure))

        interactive_backends = {
            backend.lower()
            for backend in backend_registry.list_builtin(BackendFilter.INTERACTIVE)
        }
        if matplotlib.get_backend().lower() in interactive_backends:
            for name, plot_figure in figures:
                if args.output:
                    output_path = (
                        args.output
                        if name == "decision_tree_pruning"
                        else args.output.parent / f"{name}.png"
                    )
                    plot_figure.savefig(output_path, dpi=PLOT_DPI)
            plt.show()
        else:
            for name, plot_figure in figures:
                output_path = (
                    args.output
                    if args.output and name == "decision_tree_pruning"
                    else (
                        args.output.parent / f"{name}.png"
                        if args.output
                        else Path(f"{name}.png")
                    )
                )
                plot_figure.savefig(output_path, dpi=PLOT_DPI)
                print(f"Plot saved to {output_path}")
        for _, plot_figure in figures:
            plt.close(plot_figure)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
