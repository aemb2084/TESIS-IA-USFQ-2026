using System;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Tia
{
    /// <summary>
    /// <c>export_block</c> of mcp-tia: the logic of an FB, FC or OB, network by network. The block
    /// is exported by Openness and read by code (<see cref="SimaticMlReader"/>). It reads only:
    /// nothing is imported, compiled or saved. Openness cannot export a block that does not
    /// compile (measured): that comes back as an error that says what to do.
    /// </summary>
    public sealed class TiaBlockExporter
    {
        private const string Platform = Platforms.Tia;

        private readonly ITiaBlockEngine _engine;
        private readonly Func<Task<SessionOpenResult>> _openSession;
        private readonly Action<string> _log;

        public TiaBlockExporter(ITiaBlockEngine engine, Func<Task<SessionOpenResult>> openSession, Action<string> log)
        {
            _engine = engine;
            _openSession = openSession;
            _log = log;
        }

        public async Task<ExportBlockResult> ExportAsync(ExportBlockInput input)
        {
            var result = new ExportBlockResult { Name = input.BlockName };
            var wrong = BlockToolInputs.Check(Platform, input.Platform, input.ProjectPath);
            if (wrong != null)
            {
                result.Errors.Add(wrong);
                return result;
            }
            var session = await _openSession().ConfigureAwait(false);
            if (!session.Connected)
            {
                result.Errors.Add(ProjectOpenFailures.Error(Platform, session.LastFailure, session.Message));
                return result;
            }
            var file = Path.Combine(Path.GetTempPath(), "mcp-tia-" + Guid.NewGuid().ToString("N") + ".xml");
            try
            {
                var blocks = _engine.ListBlocks(input.ProjectPath);
                var block = blocks.FirstOrDefault(candidate => string.Equals(candidate.Name, input.BlockName, StringComparison.OrdinalIgnoreCase));
                if (block == null)
                {
                    result.Errors.Add(ProjectErrors.Other(Platform, Messages.BlockNotInProject(input.BlockName, blocks.Select(candidate => candidate.Name))));
                    return result;
                }
                result.Name = block.Name;
                result.Kind = TiaBlockTools.Kind(block.Kind);
                result.Language = block.Language;
                if (result.Kind == BlockKinds.DataBlock)
                {
                    result.Errors.Add(BlockToolInputs.BlockError(Platform, block.Name, Messages.BlockWithoutLogic(block.Name)));
                }
                else if (!block.Consistent)
                {
                    result.Errors.Add(BlockToolInputs.BlockError(Platform, block.Name, Messages.BlockNotExportedNotCompiled(block.Name)));
                }
                else
                {
                    _engine.ExportBlock(input.ProjectPath, block.Name, file);
                    Fill(result, SimaticMlReader.Read(XDocument.Load(file)));
                }
            }
            catch (Exception error)
            {
                result.Networks.Clear();
                result.Block = null;
                var original = BlockToolInputs.OneLine(error);
                result.Errors.Add(ProjectOpenFailures.IsOpenElsewhere(original)
                    ? ProjectOpenFailures.Error(Platform, original, Messages.BlockNotExported(Platform, result.Name))
                    : BlockToolInputs.BlockError(Platform, result.Name, Messages.BlockNotExported(Platform, result.Name), original));
            }
            finally
            {
                File.Delete(file);
            }
            _log($"[{Platform}] export_block: {result.Name}, {result.Networks.Count(network => network.Status == NetworkStatus.Converted)}/{result.Networks.Count} networks converted, {result.Errors.Count} errors");
            return result;
        }

        private static void Fill(ExportBlockResult result, LadderReadResult read)
        {
            result.Interface = read.Interface;
            result.Block = read.Block;
            result.Networks.AddRange(read.Networks);
        }
    }
}
