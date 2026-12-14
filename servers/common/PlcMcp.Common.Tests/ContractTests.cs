using System.Text.Json;
using Json.Schema;
using PlcMcp.Common.Contract;

namespace PlcMcp.Common.Tests;

/// <summary>
/// TESIS-TASK-C1-CONTRATO, TESIS-TASK-C5-CONTRATO and TESIS-TASK-C2-CONTRATO: every fixture of schemas/fixtures against its schema, from C#.
/// Valid fixtures are plain instances; invalid ones are {"expected_path", "instance"}.
/// </summary>
public class ContractTests
{
    private static readonly string Schemas = Path.Combine(RepoRoot(), "schemas");
    private static readonly Dictionary<string, JsonSchema> Loaded = LoadSchemas();

    public static IEnumerable<object[]> Valid() => Fixtures("valid");

    public static IEnumerable<object[]> Invalid() => Fixtures("invalid");

    [Fact]
    public void TheContractDeclaresTheSchemasOfC1C2C4AndC5()
    {
        var expected = new[]
        {
            "add_block_call.input", "add_block_call.output",
            "close_project.input", "close_project.output", "compile_project.input",
            "compile_project.output", "create_project.input", "create_project.output",
            "export_block.input", "export_block.output",
            "import_block.input", "import_block.output", "io_request", "ladder_block", "ladder_edit", "ladder_test",
            "list_blocks.input", "list_blocks.output", "open_project_copy.input",
            "open_project_copy.output", "plc_error", "project_model",
            "read_project.input", "read_project.output",
            "replace_network.input", "replace_network.output",
            "update_tags.input", "update_tags.output",
        };
        Assert.Equal(expected, Loaded.Keys.OrderBy(k => k, StringComparer.Ordinal));
    }

    [Theory]
    [MemberData(nameof(Valid))]
    public void Scenario1_ValidFixturesAreAccepted(string schema, string file)
    {
        using var document = JsonDocument.Parse(File.ReadAllText(file));
        var result = Loaded[schema].Evaluate(document.RootElement, Options());
        Assert.True(result.IsValid, $"{schema}/{Path.GetFileName(file)} was rejected");
    }

    [Theory]
    [MemberData(nameof(Invalid))]
    public void Scenario2_InvalidFixturesAreRejectedWithTheFieldPath(string schema, string file)
    {
        using var document = JsonDocument.Parse(File.ReadAllText(file));
        var expected = document.RootElement.GetProperty("expected_path").GetString();
        var result = Loaded[schema].Evaluate(document.RootElement.GetProperty("instance"), Options());
        Assert.False(result.IsValid, $"{schema}/{Path.GetFileName(file)} was accepted");
        var paths = result.Details
            .Where(d => !d.IsValid && d.HasErrors)
            .Select(d => d.InstanceLocation.ToString())
            .ToList();
        Assert.Contains(expected, paths);
    }

    [Fact]
    public void ProjectModelFixturesParseIntoTheCommonTypes()
    {
        foreach (var file in Directory.GetFiles(Path.Combine(Schemas, "fixtures", "project_model", "valid")))
        {
            var model = ContractJson.Deserialize<ProjectModel>(File.ReadAllText(file));
            Assert.Contains(model.Platform, new[] { Platforms.Tia, Platforms.Logix });
            Assert.NotEmpty(model.Controller.CatalogRef);
            Assert.NotEmpty(model.Modules);
            Assert.All(model.Tags, tag => Assert.Contains(model.Modules, m => m.Slot == tag.Slot));
        }
    }

    [Fact]
    public void ASerializedPlcErrorIsValidAgainstTheContract()
    {
        var error = new PlcError
        {
            Platform = Platforms.Tia,
            Location = new PlcErrorLocation { Block = "Motor_FC", Network = 2 },
            Kind = PlcErrorKind.Syntax,
            Message = "Operando no definido",
            OriginalMessage = "Operand \"Arranque\" is not defined",
        };
        AssertValid("plc_error", ContractJson.Serialize(error));
        AssertValid("plc_error", ContractJson.Serialize(new PlcError
        {
            Platform = Platforms.Logix,
            Kind = PlcErrorKind.Other,
            Message = "x",
        }));
    }

    [Fact]
    public void SerializedToolResultsAreValidAgainstTheContract()
    {
        var created = new CreateProjectResult { ProjectPath = "D:/x/P.ACD" };
        created.Created.Add("controller:1756-L85E");
        created.NotCreated.Add(new NotCreatedItem
        {
            Item = "module:5:1756-IB99X",
            ManualInstruction = "Agregue el módulo a mano.",
            OriginalMessage = "RxIOCsE_PROFILE_NOT_FOUND",
        });
        AssertValid("create_project.output", ContractJson.Serialize(created));
        AssertValid("create_project.output", ContractJson.Serialize(new CreateProjectResult()));

        var compiled = new CompileProjectResult { Success = true, ElapsedS = 0.5 };
        AssertValid("compile_project.output", ContractJson.Serialize(compiled));
    }

    // TESIS-TASK-C5-CONTRATO, scenario 1: the common types read every valid ladder_block.
    [Fact]
    public void C5_LadderBlockFixturesParseIntoTheCommonTypes()
    {
        var files = Directory.GetFiles(Path.Combine(Schemas, "fixtures", "ladder_block", "valid"));
        Assert.True(files.Length >= 5);
        foreach (var file in files)
        {
            var block = ContractJson.Deserialize<LadderBlock>(File.ReadAllText(file));
            Assert.NotEmpty(block.Name);
            Assert.NotEmpty(block.Networks);
            Assert.All(block.Networks, network => Assert.NotEmpty(network.Outputs));
            Assert.All(block.Networks, network => Assert.All(network.Outputs, output => Assert.NotEmpty(output.Instruction)));
            // Reading and writing a block does not lose anything the contract requires.
            AssertValid("ladder_block", ContractJson.Serialize(block));
        }
    }

    [Fact]
    public void C5_TheTimerFixtureKeepsItsBranchesAndItsPreset()
    {
        var block = ContractJson.Deserialize<LadderBlock>(File.ReadAllText(
            Path.Combine(Schemas, "fixtures", "ladder_block", "valid", "temporizador.json")));

        Assert.Equal(new[] { "Arranque", "Paro" }, block.Interface.Inputs.Select(variable => variable.Name));
        Assert.Contains(block.Interface.Statics, variable => variable.Name == "Retardo" && variable.Type == LadderTypes.Timer);
        var parallel = block.Networks[0].Conditions[0];
        Assert.Equal(LadderInstructions.Or, parallel.Instruction);
        Assert.Equal(2, parallel.Branches!.Count);
        Assert.Equal("Arranque", parallel.Branches[0][0].Operand);
        var timer = block.Networks[1].Outputs[0];
        Assert.Equal(LadderInstructions.Ton, timer.Instruction);
        Assert.Equal("Retardo", timer.Instance);
        Assert.Equal(5000, timer.PresetMs);
    }

    [Fact]
    public void C5_SerializedToolResultsAreValidAgainstTheContract()
    {
        var imported = new ImportBlockResult { Imported = true, BlockName = "Motor_Retardo" };
        imported.Created.Add("block:Motor_Retardo");
        AssertValid("import_block.output", ContractJson.Serialize(imported));
        AssertValid("import_block.output", ContractJson.Serialize(new ImportBlockResult()));

        var listed = new ListBlocksResult();
        listed.Blocks.Add(new BlockInfo { Name = "Main", Kind = BlockKinds.Program, Language = "LAD" });
        listed.Blocks.Add(new BlockInfo { Name = "Motor_Retardo", Kind = BlockKinds.Aoi, Language = "RLL" });
        AssertValid("list_blocks.output", ContractJson.Serialize(listed));

        var added = new AddBlockCallResult { Added = true, Network = 2 };
        added.Created.Add("instance:Motor_Retardo_01");
        AssertValid("add_block_call.output", ContractJson.Serialize(added));
        // Nothing added: the network number is left out, not written as null.
        AssertValid("add_block_call.output", ContractJson.Serialize(new AddBlockCallResult()));
    }

    [Fact]
    public void C5_ToolInputFixturesParseIntoTheCommonTypes()
    {
        var fixtures = Path.Combine(Schemas, "fixtures");
        var import = ContractJson.Deserialize<ImportBlockInput>(File.ReadAllText(
            Path.Combine(fixtures, "import_block.input", "valid", "tia.json")));
        Assert.Equal(Platforms.Tia, import.Platform);
        Assert.Equal("Motor_Retardo", import.Block.Name);
        Assert.False(import.Overwrite);

        var call = ContractJson.Deserialize<AddBlockCallInput>(File.ReadAllText(
            Path.Combine(fixtures, "add_block_call.input", "valid", "logix.json")));
        Assert.Equal("MainRoutine", call.TargetBlock);
        Assert.Equal(new[] { "Arranque", "Paro", "Motor" }, call.Arguments.Select(argument => argument.Parameter));
        Assert.Equal("DO_000", call.Arguments[2].Operand);
    }

    [Fact]
    public void C5_TheResultOfOpenProjectCopyIsValidAgainstTheContract()
    {
        var opened = new OpenProjectCopyResult { Opened = true, ProjectPath = "D:/trabajo/P-copia.ACD", Controller = "1756-L85E" };
        opened.Blocks.Add(new BlockInfo { Name = "MainRoutine", Kind = BlockKinds.Routine, Language = "RLL" });
        AssertValid("open_project_copy.output", ContractJson.Serialize(opened));
        // Nothing copied: the path is written as null.
        AssertValid("open_project_copy.output", ContractJson.Serialize(new OpenProjectCopyResult()));
        var input = ContractJson.Deserialize<OpenProjectCopyInput>(File.ReadAllText(
            Path.Combine(Schemas, "fixtures", "open_project_copy.input", "valid", "tia.json")));
        Assert.EndsWith(".ap20", input.SourcePath);
    }

    // The servers publish the tool input as one document: the block schema is inlined.
    [Fact]
    public void C5_TheImportBlockInputIsPublishedAsOneSelfContainedSchema()
    {
        var text = ContractSchemas.ToolInput("import_block").GetRawText();
        Assert.DoesNotContain("$ref", text);
        Assert.Contains("\"TON\"", text);
        Assert.Contains("\"overwrite\"", text);
    }

    // TESIS-TASK-C2-CONTRATO: what the servers serialize is valid against the contract.
    [Fact]
    public void C2_SerializedReadResultsAreValidAgainstTheContract()
    {
        var read = new ReadProjectResult
        {
            Controller = new ControllerInfo { Name = "PLC_1", CatalogRef = "6ES7 511-1AK02-0AB0", Firmware = "V2.9", Ip = "192.168.1.10" },
        };
        read.Modules.Add(new ModuleInfo { Slot = 2, CatalogRef = "6ES7 521-1BH00-0AB0", Name = "DI_Slot02" });
        read.Tags.Add(new TagInfo { Name = "DI_000", Type = "Bool", Address = "%I0.0", Scope = TagScopes.Controller });
        var block = new BlockStructure { Name = "Motor", Kind = BlockKinds.FunctionBlock, Language = "LAD", Interface = new BlockInterface() };
        block.Interface.Inputs.Add(new InterfaceVariable { Name = "Arranque", Type = "Bool" });
        read.Blocks.Add(block);
        // A routine names its program; a block without interface says why.
        read.Blocks.Add(new BlockStructure { Name = "MainRoutine", Kind = BlockKinds.Routine, Language = "RLL", Program = "MainProgram" });
        read.Blocks.Add(new BlockStructure { Name = "Roto", Kind = BlockKinds.FunctionBlock, Language = "LAD", Note = "No compila." });
        var json = ContractJson.Serialize(read);
        AssertValid("read_project.output", json);
        Assert.Contains("\"interface\":null", json);
        Assert.DoesNotContain("\"program\":null", json);
        // Nothing read: the controller is written as null; a controller may have no IP.
        AssertValid("read_project.output", ContractJson.Serialize(new ReadProjectResult()));
        AssertValid("read_project.output", ContractJson.Serialize(new ReadProjectResult { Controller = new ControllerInfo { Name = "P", CatalogRef = "1756-L81E" } }));
    }

    [Fact]
    public void C2_SerializedExportResultsAreValidAgainstTheContract()
    {
        var ladder = ContractJson.Deserialize<LadderBlock>(File.ReadAllText(
            Path.Combine(Schemas, "fixtures", "ladder_block", "valid", "arranque_paro.json")));
        var converted = new ExportBlockResult { Name = ladder.Name, Kind = BlockKinds.FunctionBlock, Language = "LAD", Block = ladder };
        converted.Networks.Add(new ExportedNetwork { Index = 1, Status = NetworkStatus.Converted, Network = ladder.Networks[0] });
        converted.Networks.Add(new ExportedNetwork { Index = 2, Status = NetworkStatus.Empty });
        AssertValid("export_block.output", ContractJson.Serialize(converted));

        var unsupported = new ExportBlockResult { Name = "Escalar_FC", Kind = BlockKinds.Function, Language = "SCL" };
        unsupported.Networks.Add(new ExportedNetwork { Index = 1, Status = NetworkStatus.Unsupported, Reason = "El bloque está en SCL.", Source = "IF x THEN" });
        var json = ContractJson.Serialize(unsupported);
        AssertValid("export_block.output", json);
        Assert.Contains("\"block\":null", json);
        Assert.DoesNotContain("\"network\"", json);

        // The block does not exist: no kind, only the error.
        var missing = new ExportBlockResult { Name = "No_Existe" };
        missing.Errors.Add(new PlcError { Platform = Platforms.Tia, Kind = PlcErrorKind.Other, Message = "No existe." });
        AssertValid("export_block.output", ContractJson.Serialize(missing));
    }

    [Fact]
    public void C2_ToolFixturesParseIntoTheCommonTypes()
    {
        var fixtures = Path.Combine(Schemas, "fixtures");
        var input = ContractJson.Deserialize<ExportBlockInput>(File.ReadAllText(
            Path.Combine(fixtures, "export_block.input", "valid", "logix_rutina.json")));
        Assert.Equal(Platforms.Logix, input.Platform);
        Assert.Equal("MainRoutine", input.BlockName);
        Assert.Equal("MainProgram", input.Program);
        Assert.Null(ContractJson.Deserialize<ExportBlockInput>(File.ReadAllText(
            Path.Combine(fixtures, "export_block.input", "valid", "tia.json"))).Program);
        Assert.EndsWith(".ap20", ContractJson.Deserialize<ReadProjectInput>(File.ReadAllText(
            Path.Combine(fixtures, "read_project.input", "valid", "tia.json"))).ProjectPath);

        var read = ContractJson.Deserialize<ReadProjectResult>(File.ReadAllText(
            Path.Combine(fixtures, "read_project.output", "valid", "logix.json")));
        Assert.Equal("1756-L85E", read.Controller!.CatalogRef);
        Assert.Equal(new[] { 1, 2 }, read.Modules.Select(module => module.Slot));
        Assert.Contains(read.Tags, tag => tag.Name == "DI_000" && tag.Address == "Local:1:I.Data.0");
        Assert.Contains(read.Blocks, block => block.Kind == BlockKinds.Routine && block.Program == "MainProgram" && block.Interface == null);
        Assert.Contains(read.Blocks, block => block.Kind == BlockKinds.Aoi && block.Interface!.Outputs.Single().Name == "Motor");

        var exported = ContractJson.Deserialize<ExportBlockResult>(File.ReadAllText(
            Path.Combine(fixtures, "export_block.output", "valid", "red_fuera_del_modelo.json")));
        Assert.Null(exported.Block);
        Assert.Equal(new[] { NetworkStatus.Converted, NetworkStatus.Unsupported }, exported.Networks.Select(network => network.Status));
        Assert.Equal("COIL", exported.Networks[0].Network!.Outputs[0].Instruction);
        Assert.Contains("ON_OFF_AOI", exported.Networks[1].Source);
    }

    // The servers publish the inputs of the reading tools as self-contained schemas.
    [Fact]
    public void C2_TheInputsOfTheReadingToolsArePublished()
    {
        Assert.Contains("\"project_path\"", ContractSchemas.ToolInput("read_project").GetRawText());
        var export = ContractSchemas.ToolInput("export_block").GetRawText();
        Assert.Contains("\"block_name\"", export);
        Assert.Contains("\"program\"", export);
    }

    // TESIS-TASK-C4-CONTRATO: the edit proposal and replace_network in the common types.
    [Fact]
    public void C4_LadderEditFixturesParseIntoTheCommonTypes()
    {
        var folder = Path.Combine(Schemas, "fixtures", "ladder_edit", "valid");
        var preset = ContractJson.Deserialize<LadderEdit>(File.ReadAllText(Path.Combine(folder, "cambiar_preajuste.json")));
        Assert.True(preset.Possible);
        Assert.Equal(new[] { 2 }, preset.ChangedNetworks);
        Assert.Empty(preset.AddedNetworks);
        Assert.Equal(8000, preset.Block!.Networks[1].Outputs[0].PresetMs);
        AssertValid("ladder_edit", ContractJson.Serialize(preset));

        var removed = ContractJson.Deserialize<LadderEdit>(File.ReadAllText(Path.Combine(folder, "quitar_red.json")));
        Assert.Equal(new[] { 3 }, removed.RemovedNetworks);

        var impossible = ContractJson.Deserialize<LadderEdit>(File.ReadAllText(Path.Combine(folder, "no_posible.json")));
        Assert.False(impossible.Possible);
        Assert.Null(impossible.Block);
        var json = ContractJson.Serialize(impossible);
        Assert.Contains("\"block\":null", json);
        AssertValid("ladder_edit", json);
    }

    [Fact]
    public void C4_ReplaceNetworkParsesAndSerializesAgainstTheContract()
    {
        var fixtures = Path.Combine(Schemas, "fixtures", "replace_network.input", "valid");
        var tia = ContractJson.Deserialize<ReplaceNetworkInput>(File.ReadAllText(Path.Combine(fixtures, "tia.json")));
        Assert.Equal((Platforms.Tia, "Motor_Retardo", 2), (tia.Platform, tia.BlockName, tia.Index));
        Assert.Null(tia.Program);
        Assert.Equal(LadderInstructions.Ton, tia.Network.Outputs[0].Instruction);
        var json = ContractJson.Serialize(tia);
        Assert.DoesNotContain("\"program\"", json);
        AssertValid("replace_network.input", json);
        var routine = ContractJson.Deserialize<ReplaceNetworkInput>(File.ReadAllText(Path.Combine(fixtures, "logix_rutina.json")));
        Assert.Equal(("MainProgram", 0), (routine.Program, routine.Index));

        AssertValid("replace_network.output", ContractJson.Serialize(new ReplaceNetworkResult { Replaced = true, Index = 2 }));
        var missing = new ReplaceNetworkResult { Index = 7 };
        missing.Errors.Add(new PlcError { Platform = Platforms.Logix, Kind = PlcErrorKind.Other, Message = "No existe." });
        AssertValid("replace_network.output", ContractJson.Serialize(missing));
    }

    // The network is a reference to a part of the block schema: it is inlined too.
    [Fact]
    public void C4_TheReplaceNetworkInputIsPublishedAsOneSelfContainedSchema()
    {
        var text = ContractSchemas.ToolInput("replace_network").GetRawText();
        Assert.DoesNotContain("$ref", text);
        Assert.Contains("\"TON\"", text);
        Assert.Contains("\"index\"", text);
        // Only the network, not the whole block.
        Assert.DoesNotContain("\"statics\"", text);
    }

    // TESIS-TASK-CONSOLA-CONVERSACION: close_project in the common types.
    [Fact]
    public void CloseProjectParsesAndSerializesAgainstTheContract()
    {
        var fixtures = Path.Combine(Schemas, "fixtures", "close_project.input", "valid");
        foreach (var platform in new[] { Platforms.Tia, Platforms.Logix })
        {
            var input = ContractJson.Deserialize<CloseProjectInput>(File.ReadAllText(Path.Combine(fixtures, platform + ".json")));
            Assert.Equal(platform, input.Platform);
            AssertValid("close_project.input", ContractJson.Serialize(input));
        }

        var outputs = Path.Combine(Schemas, "fixtures", "close_project.output", "valid");
        var closed = ContractJson.Deserialize<CloseProjectResult>(File.ReadAllText(Path.Combine(outputs, "cerrado.json")));
        Assert.True(closed.Closed);
        Assert.EndsWith("Mezcladora_01.ap20", closed.ProjectPath);
        var nothing = ContractJson.Deserialize<CloseProjectResult>(File.ReadAllText(Path.Combine(outputs, "nada_abierto.json")));
        Assert.False(nothing.Closed);
        Assert.Null(nothing.ProjectPath);
        // The path is always written, also when it is null: the schema requires the field.
        Assert.Contains("\"project_path\":null", ContractJson.Serialize(nothing));
        AssertValid("close_project.output", ContractJson.Serialize(nothing));
    }

    // TESIS-TASK-C5-DOCUMENTAR-TAGS: update_tags in the common types.
    [Fact]
    public void UpdateTagsParsesAndSerializesAgainstTheContract()
    {
        var fixtures = Path.Combine(Schemas, "fixtures", "update_tags.input", "valid");
        foreach (var platform in new[] { Platforms.Tia, Platforms.Logix })
        {
            var input = ContractJson.Deserialize<UpdateTagsInput>(File.ReadAllText(Path.Combine(fixtures, platform + ".json")));
            Assert.Equal(platform, input.Platform);
            Assert.Equal(("DI_005", "Bomba_Acido_Marcha"), (input.Tags[0].Name, input.Tags[0].NewName));
            Assert.Null(input.Tags[1].NewName);
            Assert.Null(input.Tags[2].Comment);
            var json = ContractJson.Serialize(input);
            // A field that was not given is not written: it would mean "change it".
            Assert.DoesNotContain("null", json);
            AssertValid("update_tags.input", json);
        }

        var outputs = Path.Combine(Schemas, "fixtures", "update_tags.output", "valid");
        var manual = ContractJson.Deserialize<UpdateTagsResult>(File.ReadAllText(Path.Combine(outputs, "logix_nombre_manual.json")));
        Assert.True(manual.Updated[0].Commented);
        Assert.False(manual.Updated[0].Renamed);
        Assert.Contains("Controller Tags", manual.NotUpdated[0].ManualInstruction);
        AssertValid("update_tags.output", ContractJson.Serialize(manual));
        AssertValid("update_tags.output", ContractJson.Serialize(new UpdateTagsResult()));
        Assert.Contains("\"new_name\"", ContractSchemas.ToolInput("update_tags").GetRawText());
    }

    internal static void AssertValid(string schema, string json)
    {
        using var document = JsonDocument.Parse(json);
        Assert.True(Loaded[schema].Evaluate(document.RootElement, Options()).IsValid, json);
    }

    private static EvaluationOptions Options() => new() { OutputFormat = OutputFormat.List };

    private static IEnumerable<object[]> Fixtures(string kind)
    {
        var root = Path.Combine(Schemas, "fixtures");
        foreach (var folder in Directory.GetDirectories(root).OrderBy(f => f, StringComparer.Ordinal))
        {
            var cases = Path.Combine(folder, kind);
            if (!Directory.Exists(cases))
            {
                continue;
            }
            foreach (var file in Directory.GetFiles(cases, "*.json").OrderBy(f => f, StringComparer.Ordinal))
            {
                yield return new object[] { Path.GetFileName(folder), file };
            }
        }
    }

    private static Dictionary<string, JsonSchema> LoadSchemas()
    {
        var loaded = new Dictionary<string, JsonSchema>(StringComparer.Ordinal);
        foreach (var file in Directory.GetFiles(Schemas, "*.schema.json"))
        {
            var schema = JsonSchema.FromText(File.ReadAllText(file));
            SchemaRegistry.Global.Register(schema);
            loaded[Path.GetFileName(file).Replace(".schema.json", "")] = schema;
        }
        return loaded;
    }

    private static string RepoRoot()
    {
        var folder = new DirectoryInfo(AppContext.BaseDirectory);
        while (folder != null && !File.Exists(Path.Combine(folder.FullName, "PlcMcp.slnx")))
        {
            folder = folder.Parent;
        }
        return folder?.FullName ?? throw new InvalidOperationException("PlcMcp.slnx not found");
    }
}
