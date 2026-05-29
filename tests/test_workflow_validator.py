import unittest

from workflow_validator import validate_workflow_prompt


class WorkflowValidatorTests(unittest.TestCase):
    def test_rejects_missing_class_type_before_execution(self):
        result = validate_workflow_prompt({"1": {"inputs": {}}})

        self.assertFalse(result["valid"])
        self.assertIn("missing_class_type", {error["code"] for error in result["errors"]})

    def test_rejects_dangling_node_links(self):
        prompt = {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {}},
            "2": {"class_type": "KSampler", "inputs": {"model": ["99", 0]}},
        }

        result = validate_workflow_prompt(
            prompt,
            known_class_types={"CheckpointLoaderSimple", "KSampler"},
        )

        self.assertFalse(result["valid"])
        self.assertIn("dangling_link", {error["code"] for error in result["errors"]})

    def test_rejects_duplicate_shellagent_io_names(self):
        prompt = {
            "1": {
                "class_type": "ShellAgentPluginInputText",
                "inputs": {"input_name": "seed_text"},
            },
            "2": {
                "class_type": "ShellAgentPluginInputText",
                "inputs": {"input_name": "seed_text"},
            },
        }

        result = validate_workflow_prompt(
            prompt,
            known_class_types={"ShellAgentPluginInputText"},
        )

        self.assertFalse(result["valid"])
        self.assertIn("duplicate_input_name", {error["code"] for error in result["errors"]})

    def test_rejects_duplicate_boolean_input_names(self):
        prompt = {
            "1": {
                "class_type": "ShellAgentPluginInputBoolean",
                "inputs": {"input_name": "enabled"},
            },
            "2": {
                "class_type": "ShellAgentPluginInputBoolean",
                "inputs": {"input_name": "enabled"},
            },
        }

        result = validate_workflow_prompt(
            prompt,
            known_class_types={"ShellAgentPluginInputBoolean"},
        )

        self.assertFalse(result["valid"])
        self.assertIn("duplicate_input_name", {error["code"] for error in result["errors"]})

    def test_rejects_unknown_class_type(self):
        result = validate_workflow_prompt(
            {"1": {"class_type": "NotInstalledCustomNode", "inputs": {}}},
            known_class_types={"ShellAgentPluginInputText"},
        )

        self.assertFalse(result["valid"])
        self.assertIn("unknown_class_type", {error["code"] for error in result["errors"]})

    def test_rejects_workflow_cycles(self):
        prompt = {
            "1": {"class_type": "A", "inputs": {"x": ["2", 0]}},
            "2": {"class_type": "B", "inputs": {"x": ["1", 0]}},
        }

        result = validate_workflow_prompt(prompt, known_class_types={"A", "B"})

        self.assertFalse(result["valid"])
        self.assertIn("cycle_detected", {error["code"] for error in result["errors"]})

    def test_accepts_valid_prompt_with_links_and_unique_shellagent_io(self):
        prompt = {
            "1": {
                "class_type": "ShellAgentPluginInputText",
                "inputs": {"input_name": "prompt_text"},
            },
            "2": {"class_type": "SomePromptNode", "inputs": {"text": ["1", 0]}},
            "3": {
                "class_type": "ShellAgentPluginSaveImage",
                "inputs": {"images": ["2", 0], "output_name": "result_image"},
            },
        }

        result = validate_workflow_prompt(
            prompt,
            known_class_types={
                "ShellAgentPluginInputText",
                "SomePromptNode",
                "ShellAgentPluginSaveImage",
            },
        )

        self.assertTrue(result["valid"])
        self.assertEqual([], result["errors"])
        self.assertEqual(3, result["node_count"])


if __name__ == "__main__":
    unittest.main()
