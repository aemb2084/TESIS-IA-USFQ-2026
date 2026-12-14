using System.Reflection;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace PlcMcp.Common.Contract;

/// <summary>
/// The JSON Schema files of <c>schemas/</c>, embedded in this assembly at build time so that
/// both servers publish the same tool inputs. They are never copied by hand.
/// </summary>
public static class ContractSchemas
{
    private const string Prefix = "schemas/";
    private const string Suffix = ".schema.json";

    /// <summary>
    /// The input schema of a tool (<c>&lt;tool&gt;.input.schema.json</c>) as one self-contained
    /// document: every <c>$ref</c> to another contract file is replaced by that file's content.
    /// </summary>
    public static JsonElement ToolInput(string tool)
    {
        var node = Bundle(Load(tool + ".input"), root: true);
        using var document = JsonDocument.Parse(node.ToJsonString());
        return document.RootElement.Clone();
    }

    private static JsonNode Load(string name)
    {
        var assembly = typeof(ContractSchemas).GetTypeInfo().Assembly;
        using var stream = assembly.GetManifestResourceStream(Prefix + name + Suffix)
            ?? throw new KeyNotFoundException($"The contract has no schema '{name}'.");
        using var reader = new StreamReader(stream);
        return JsonNode.Parse(reader.ReadToEnd())
            ?? throw new JsonException($"The schema '{name}' is empty.");
    }

    private static JsonNode Bundle(JsonNode node, bool root)
    {
        switch (node)
        {
            case JsonObject item when item["$ref"] is JsonValue reference:
                // "file.schema.json" or "file.schema.json#/a/b": the part the pointer selects.
                var target = reference.GetValue<string>();
                var hash = target.IndexOf('#');
                var file = hash < 0 ? target : target.Substring(0, hash);
                var selected = Load(file.Substring(0, file.Length - Suffix.Length));
                if (hash >= 0)
                {
                    foreach (var step in target.Substring(hash + 1).Split(new[] { '/' }, StringSplitOptions.RemoveEmptyEntries))
                    {
                        selected = selected[step] ?? throw new KeyNotFoundException($"The contract has no '{target}'.");
                    }
                }
                return Bundle(selected, root: false);
            case JsonObject item:
                var copy = new JsonObject();
                foreach (var pair in item)
                {
                    // Only the root keeps its identity: an inlined schema must not declare another.
                    if (!root && (pair.Key == "$schema" || pair.Key == "$id"))
                    {
                        continue;
                    }
                    copy[pair.Key] = pair.Value == null ? null : Bundle(pair.Value, root: false);
                }
                return copy;
            case JsonArray list:
                var items = new JsonArray();
                foreach (var element in list)
                {
                    items.Add(element == null ? null : Bundle(element, root: false));
                }
                return items;
            default:
                return node.DeepClone();
        }
    }
}
